# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bundled identity server (WP-M1-06; authentication.md, "Identity server settings").

The checks read the running realm of an installed stack and compare each security setting with
the specification, one test per setting, so that the security evidence can cite them. Helpers:
the realm read and changed through Keycloak's administration interface, and a browser that signs
in through the gateway."""

import base64
import hashlib
import hmac
import html
import json
import re
import secrets
import shutil
import ssl
import struct
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from datalab_common.testing_stack import HOSTNAME, Stack

ORIGIN: Final = f"https://{HOSTNAME}"
REALM_PATH: Final = "/auth/realms/datalab"
CALLBACK: Final = f"{ORIGIN}/api/v1/auth/callback"
CONSOLE: Final = f"{ORIGIN}/auth/admin/datalab/console/"
SIGN_IN_ERROR: Final = (
    "Email or password is incorrect. After several attempts, wait a few minutes before trying "
    "again."
)

# Runs in the API's container, on the internal network: the administration interface of the
# `master` realm is never routed by the gateway. Reads {password, calls} on standard input.
ADMIN_SCRIPT: Final = """
import json, sys, httpx
spec = json.loads(sys.stdin.read())
base = "https://keycloak:8443/auth"
with httpx.Client(verify="/run/secrets/datalab/tls/ca.pem", timeout=60) as client:
    token = client.post(
        base + "/realms/master/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": "admin-cli", "username": "admin",
              "password": spec["password"]},
    )
    token.raise_for_status()
    headers = {"Authorization": "Bearer " + token.json()["access_token"]}
    results = []
    for method, path, body in spec["calls"]:
        answer = client.request(method, base + "/admin/realms/datalab" + path, headers=headers,
                                json=body)
        kind = answer.headers.get("content-type", "")
        content = answer.json() if answer.content and kind.startswith("application/json") else None
        results.append([answer.status_code, content, answer.headers.get("location", "")])
print(json.dumps(results))
"""


@dataclass
class Realm:
    """The running `datalab` realm, through the bootstrap administrator of `master`."""

    stack: Stack
    password: str = field(repr=False, default="")

    def calls(self, *requests: tuple[str, str, object]) -> list[tuple[int, Any, str]]:
        if not self.password:
            self.password = self.stack.secret("keycloak/admin_password")
        answer = self.stack.docker(
            "exec",
            "-i",
            f"{self.stack.project}-api-1",
            "python",
            "-c",
            ADMIN_SCRIPT,
            stdin=json.dumps({"password": self.password, "calls": list(requests)}),
        )
        return [(status, body, location) for status, body, location in json.loads(answer.stdout)]

    def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        status, content, _ = self.calls((method, path, body))[0]
        return status, content

    def get(self, path: str) -> Any:
        status, content = self.call("GET", path)
        assert status == 200, (path, status, content)
        return content

    def settings(self) -> dict[str, Any]:
        return dict(self.get(""))

    def create_user(self, password: str, *, temporary: bool = False) -> tuple[str, str]:
        """A new user with this password; its email and id."""
        email = f"user-{secrets.token_hex(4)}@example.org"
        body = {
            "username": email,
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "firstName": "Test",
            "lastName": "User",
            "credentials": [{"type": "password", "value": password, "temporary": temporary}],
        }
        status, _, location = self.calls(("POST", "/users", body))[0]
        assert status == 201, status
        return email, location.rsplit("/", 1)[-1]

    def set_password(self, user_id: str, password: str, *, temporary: bool = False) -> int:
        body = {"type": "password", "value": password, "temporary": temporary}
        return self.call("PUT", f"/users/{user_id}/reset-password", body)[0]

    def grant(self, user_id: str, role: str) -> None:
        found = self.get(f"/roles/{role}")
        assert self.call("POST", f"/users/{user_id}/role-mappings/realm", [found])[0] == 204


def strong_password() -> str:
    return "Long and unusual " + secrets.token_urlsafe(12)


@dataclass
class Browser:
    """Signs in through the gateway, as a browser does: cookies kept, redirects not followed."""

    stack: Stack
    client: httpx.Client = field(init=False)
    verifier: str = field(init=False, default_factory=lambda: secrets.token_urlsafe(48))
    redirect: str = field(init=False, default=CALLBACK)

    def __post_init__(self) -> None:
        self.client = httpx.Client(
            base_url=ORIGIN,
            verify=ssl.create_default_context(cafile=self.stack.authority),
            follow_redirects=False,
            timeout=60,
        )

    def open(
        self, *, client_id: str = "datalab", redirect: str = CALLBACK, locale: str | None = None
    ) -> httpx.Response:
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        query = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "scope": "openid",
            "state": secrets.token_urlsafe(16),
            "nonce": secrets.token_urlsafe(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if locale:
            query["ui_locales"] = locale
        self.redirect = redirect
        return self.client.get(f"{REALM_PATH}/protocol/openid-connect/auth?{urlencode(query)}")

    def submit(self, page: httpx.Response, fields: dict[str, str]) -> httpx.Response:
        found = re.search(r'<form[^>]*action="([^"]+)"', page.text)
        assert found, page.text[:2000]
        return self.follow(self.client.post(html.unescape(found.group(1)), data=fields))

    def follow(self, answer: httpx.Response) -> httpx.Response:
        """Follow the identity server's own redirects (to a required action, say), never the
        final one to the client."""
        while (
            answer.status_code in {302, 303}
            and answer.headers["location"].startswith(f"{ORIGIN}/auth/")
            and not answer.headers["location"].startswith(self.redirect)
        ):
            answer = self.client.get(answer.headers["location"])
        return answer

    def sign_in(self, email: str, password: str, **opening: str) -> httpx.Response:
        return self.submit(self.open(**opening), {"username": email, "password": password})

    def token(self, answer: httpx.Response, *, client_id: str, redirect: str) -> dict[str, Any]:
        """Exchange the code of a successful sign-in, for a public client."""
        code = parse_qs(urlsplit(answer.headers["location"]).query)["code"][0]
        exchanged = self.client.post(
            f"{REALM_PATH}/protocol/openid-connect/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "redirect_uri": redirect,
                "code_verifier": self.verifier,
            },
        )
        assert exchanged.status_code == 200, exchanged.text
        return dict(exchanged.json())


def signed_in(answer: httpx.Response, redirect: str = CALLBACK) -> bool:
    location = answer.headers.get("location", "")
    return answer.status_code == 302 and location.startswith(redirect) and "code=" in location


def totp(secret: bytes, at: float | None = None) -> str:
    """The time-based one-time code of RFC 6238 (HMAC-SHA-1, 6 digits, 30 seconds)."""
    counter = int((time.time() if at is None else at) // 30)
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


@dataclass(frozen=True)
class FirstRun:
    """What the first visits of a new installation showed (criterion 6), observed before any
    other test creates a user."""

    offered: httpx.Response
    expired: httpx.Response
    wrong_code: httpx.Response
    weak_password: httpx.Response
    created: httpx.Response
    replayed: httpx.Response
    email: str
    password: str
    afterwards: httpx.Response


def replace_setup_record(stack: Stack, record: str) -> None:
    """Rewrite the setup code's record in the identity server's secrets, as its owner."""
    stack.docker(
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "--entrypoint",
        "sh",
        "-v",
        f"{stack.project}_secrets:/s",
        "datalab/api:dev",
        "-c",
        "cat > /s/keycloak/.setup_code && chmod 0400 /s/keycloak/.setup_code"
        " && mv -f /s/keycloak/.setup_code /s/keycloak/setup_code",
        stdin=record,
    )


@pytest.fixture(scope="session")
def first_run(stack: Stack) -> FirstRun:
    found = re.search(r"setup code ([A-Z2-7]{4}(?:-[A-Z2-7]{4})+)", stack.install_output)
    assert found, stack.install_output
    code = found.group(1)
    email, password = f"admin-{secrets.token_hex(4)}@example.org", strong_password()

    def attempt(setup_code: str, chosen: str) -> httpx.Response:
        browser = Browser(stack)
        fields = {
            "setupCode": setup_code,
            "email": email,
            "firstName": "Ada",
            "lastName": "Admin",
            "password": chosen,
            "password-confirm": chosen,
        }
        return browser.submit(browser.open(), fields)

    offered = Browser(stack).open()
    record = stack.secret("keycloak/setup_code")
    replace_setup_record(stack, json.dumps({**json.loads(record), "expires": int(time.time()) - 1}))
    expired = attempt(code, password)
    replace_setup_record(stack, record)
    wrong_code = attempt("AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH", password)
    weak_password = attempt(code, "short")
    # A form opened before the creation and sent after it, with the right code.
    stale = Browser(stack)
    stale_form = stale.open()
    created = attempt(code.lower().replace("-", " "), password)
    replayed = stale.submit(
        stale_form,
        {
            "setupCode": code,
            "email": f"second-{email}",
            "firstName": "Second",
            "lastName": "Admin",
            "password": password,
            "password-confirm": password,
        },
    )
    afterwards = Browser(stack).open()
    return FirstRun(
        offered, expired, wrong_code, weak_password, created, replayed, email, password, afterwards
    )


@pytest.fixture(scope="session")
def realm(stack: Stack, first_run: FirstRun) -> Realm:
    # The first visits come before any other test creates a user.
    return Realm(stack)


# --- The first administrator (criterion 6) -----------------------------------------------


@pytest.mark.req("NFR-SEC-035")
def test_with_no_account_the_sign_in_page_asks_for_the_setup_code(first_run: FirstRun) -> None:
    assert "Create the first administrator" in first_run.offered.text
    assert 'name="setupCode"' in first_run.offered.text
    assert 'name="username"' not in first_run.offered.text


@pytest.mark.req("NFR-SEC-035")
def test_without_the_right_setup_code_no_administrator_is_created(
    first_run: FirstRun, realm: Realm
) -> None:
    assert "The setup code has expired" in first_run.expired.text
    assert "not the one printed by the installer" in first_run.wrong_code.text
    assert "Invalid password: minimum length 12." in first_run.weak_password.text
    for answer in (first_run.expired, first_run.wrong_code, first_run.weak_password):
        assert not signed_in(answer)
    found = realm.get(f"/users?email={first_run.email}&exact=true")
    assert len(found) == 1  # only the one created with the right code


@pytest.mark.req("NFR-SEC-035")
def test_the_setup_code_creates_one_platform_administrator_once(
    first_run: FirstRun, realm: Realm, stack: Stack
) -> None:
    page = first_run.created
    assert signed_in(page), (page.status_code, re.findall(r'(?:name|id)="([^"]+)"', page.text))
    user = realm.get(f"/users?email={first_run.email}&exact=true")[0]
    assert (user["firstName"], user["lastName"], user["emailVerified"]) == ("Ada", "Admin", True)
    user = realm.get(f"/users?email={first_run.email}&exact=true")[0]
    roles = {role["name"] for role in realm.get(f"/users/{user['id']}/role-mappings/realm")}
    assert "platform-admin" in roles
    # A form opened earlier and sent with the right code creates nobody.
    assert not signed_in(first_run.replayed)
    assert realm.get(f"/users?email=second-{first_run.email}&exact=true") == []
    # From then on the usual sign-in page: the code never works again.
    assert 'name="setupCode"' not in first_run.afterwards.text
    assert 'name="username"' in first_run.afterwards.text
    assert signed_in(Browser(stack).sign_in(first_run.email, first_run.password))


@pytest.fixture
def browser(stack: Stack, first_run: FirstRun) -> Browser:
    return Browser(stack)


# --- The sign-in page ---------------------------------------------------------------------


@pytest.mark.req("FR-WS-001")
@pytest.mark.parametrize(
    ("locale", "title"), [("en", "Sign in to DataLab"), ("fr", "Se connecter à DataLab")]
)
def test_the_sign_in_page_has_the_datalab_theme_and_loads_nothing_from_elsewhere(
    browser: Browser, locale: str, title: str
) -> None:
    page = browser.open(locale=locale)
    assert page.status_code == 200
    assert title in page.text
    assert "/login/datalab/css/datalab.css" in page.text
    policy = page.headers["content-security-policy"]
    assert "default-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    addresses = re.findall(r'(?:href|src|action)="([^"]+)"', page.text)
    addresses += re.findall(r'"(https?://[^"]+)"', page.text)
    assert addresses
    for address in addresses:
        assert address.startswith(("/", f"{ORIGIN}/", "#")), address
    for resource in re.findall(r'(?:href|src)="(/auth/resources/[^"]+)"', page.text):
        assert browser.client.get(resource).status_code == 200, resource


# What a stylesheet or a script loads: `url(...)` and `@import` targets, and module specifiers.
LOADED = re.compile(
    r"""url\(\s*['"]?([^'")\s]+)|@import\s+['"]([^'"]+)|"""
    r"""\bimport\s*(?:[\w*{}\s,]+\s*from\s*)?['"]([^'"]+)['"]|\bimport\(\s*['"]([^'"]+)"""
)


@pytest.mark.req("FR-WS-082")
@pytest.mark.req("NFR-SEC-006")
def test_the_sign_in_page_and_everything_it_loads_come_from_the_deployment(
    browser: Browser,
) -> None:
    """WP-M1-14, acceptance criterion 7, for the one interface that exists before WP-M1-16."""
    page = browser.open(locale="en")
    imports = re.findall(r'<script type="importmap">(.*?)</script>', page.text, re.DOTALL)
    mapped = [target for found in imports for target in json.loads(found)["imports"].values()]
    pending = [*re.findall(r'(?:href|src)="(/[^/"][^"]*)"', page.text), *mapped]
    seen: set[str] = set()
    while pending:
        address = pending.pop()
        assert address.startswith(("/", f"{ORIGIN}/", "data:", "#")), address
        path = address.removeprefix(ORIGIN).split("#")[0]
        if not path.startswith("/auth/resources/") or path in seen:
            continue
        seen.add(path)
        answer = browser.client.get(path)
        assert answer.status_code == 200, path
        kind = answer.headers.get("content-type", "")
        if "css" in kind or "javascript" in kind:
            for groups in LOADED.findall(answer.text):
                target = next(part for part in groups if part)
                if not target.startswith(("/", "data:", "#", "http")) and "/" in path:
                    target = path.rsplit("/", 1)[0] + "/" + target  # relative to the resource
                pending.append(target)
    assert any(path.endswith(".css") for path in seen)
    assert any(path.endswith(".js") for path in seen)


def test_only_the_datalab_realm_is_routed(browser: Browser) -> None:
    for path in (
        "/auth/",
        "/auth/realms/master/account",
        "/auth/admin/master/console/",
        "/auth/realms/master/protocol/openid-connect/certs",
        "/auth/admin/realms/master/users",
    ):
        assert browser.client.get(path).status_code == 404, path
    discovery = browser.client.get(f"{REALM_PATH}/.well-known/openid-configuration").json()
    assert discovery["issuer"] == f"{ORIGIN}{REALM_PATH}"


# --- One check per setting of authentication.md, "Identity server settings" --------------


@pytest.mark.req("NFR-SEC-003")
def test_setting_password_hashing_is_argon2id(realm: Realm) -> None:
    assert "hashAlgorithm(argon2)" in realm.settings()["passwordPolicy"]
    _, user = realm.create_user(strong_password())
    stored = [
        item for item in realm.get(f"/users/{user}/credentials") if item["type"] == "password"
    ]
    data = json.loads(stored[0]["credentialData"])
    assert data["algorithm"] == "argon2"
    assert data["additionalParameters"]["type"] == ["id"]


@pytest.mark.req("FR-WS-002")
def test_setting_password_policy(realm: Realm) -> None:
    rules = set(realm.settings()["passwordPolicy"].split(" and "))
    assert rules == {
        "length(12)",
        "maxLength(128)",
        "notEmail(undefined)",
        "passwordBlacklist(common-passwords.txt)",
        "passwordHistory(3)",
        "hashAlgorithm(argon2)",
    }
    # No composition rule: no digits, upper case, lower case or special characters required.
    assert not [
        rule
        for rule in rules
        if rule.split("(")[0] in {"digits", "upperCase", "lowerCase", "specialChars"}
    ]


@pytest.mark.req("FR-WS-003")
def test_setting_two_factor(realm: Realm) -> None:
    settings = realm.settings()
    assert (
        settings["otpPolicyType"],
        settings["otpPolicyDigits"],
        settings["otpPolicyPeriod"],
    ) == (
        "totp",
        6,
        30,
    )
    actions = {item["alias"]: item for item in realm.get("/authentication/required-actions")}
    # Optional per user, and can be made mandatory for all local accounts (a default action).
    assert actions["CONFIGURE_TOTP"]["enabled"] and not actions["CONFIGURE_TOTP"]["defaultAction"]
    assert actions["CONFIGURE_RECOVERY_AUTHN_CODES"]["enabled"]
    flows = realm.get("/authentication/flows/browser/executions")
    second_step = {step.get("providerId"): step["requirement"] for step in flows}
    assert second_step["auth-otp-form"] == "ALTERNATIVE"
    # The recovery codes can stand for the one-time code at sign-in.
    assert second_step["auth-recovery-authn-code-form"] == "ALTERNATIVE"


@pytest.mark.req("FR-WS-004")
def test_setting_brute_force_protection(realm: Realm) -> None:
    settings = realm.settings()
    assert {
        name: settings[name]
        for name in (
            "bruteForceProtected",
            "permanentLockout",
            "failureFactor",
            "waitIncrementSeconds",
            "maxFailureWaitSeconds",
            "bruteForceStrategy",
            "maxDeltaTimeSeconds",
            "quickLoginCheckMilliSeconds",
        )
    } == {
        "bruteForceProtected": True,
        "permanentLockout": False,
        "failureFactor": 5,
        "waitIncrementSeconds": 30,
        "maxFailureWaitSeconds": 900,
        "bruteForceStrategy": "LINEAR",
        "maxDeltaTimeSeconds": 43200,
        "quickLoginCheckMilliSeconds": 0,
    }


@pytest.mark.req("T-NET-07")
def test_setting_one_sign_in_error_for_unknown_email_and_wrong_password(
    realm: Realm, stack: Stack
) -> None:
    email, _ = realm.create_user(strong_password())
    wrong = Browser(stack).sign_in(email, "not the password at all")
    unknown = Browser(stack).sign_in(f"nobody-{secrets.token_hex(4)}@example.org", "whatever it is")
    assert SIGN_IN_ERROR in wrong.text
    assert SIGN_IN_ERROR in unknown.text
    assert wrong.text.count("incorrect") == unknown.text.count("incorrect") == 1


@pytest.mark.req("FR-WS-008")
def test_setting_password_reset_without_a_mail_server(realm: Realm) -> None:
    settings = realm.settings()
    # No mail server configured in the test installation: reset by an administrator only.
    assert settings["resetPasswordAllowed"] is False
    assert settings["smtpServer"] == {}
    assert settings["actionTokenGeneratedByUserLifespan"] == 1800


@pytest.mark.req("FR-WS-020")
def test_setting_self_registration_is_off(realm: Realm, browser: Browser) -> None:
    assert realm.settings()["registrationAllowed"] is False
    assert "registration" not in browser.open().text.lower()


def test_setting_email_as_user_name(realm: Realm, stack: Stack) -> None:
    settings = realm.settings()
    assert settings["registrationEmailAsUsername"] is True
    assert settings["loginWithEmailAllowed"] is True
    assert settings["duplicateEmailsAllowed"] is False
    password = strong_password()
    email, _ = realm.create_user(password)
    # Compared case-insensitively.
    assert signed_in(Browser(stack).sign_in(email.upper(), password))
    copy = {"username": email.upper(), "email": email.upper(), "enabled": True}
    assert realm.call("POST", "/users", copy)[0] == 409


def test_setting_one_confidential_client_with_pkce_and_an_exact_redirect(realm: Realm) -> None:
    clients = realm.get("/clients?clientId=datalab")
    assert len(clients) == 1
    client = clients[0]
    assert client["publicClient"] is False
    assert client["clientAuthenticatorType"] == "client-secret"
    assert (client["standardFlowEnabled"], client["implicitFlowEnabled"]) == (True, False)
    assert client["directAccessGrantsEnabled"] is False
    assert client["serviceAccountsEnabled"] is False
    assert client["redirectUris"] == [CALLBACK]
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"


def test_setting_no_client_of_the_realm_has_the_implicit_or_password_grant(
    realm: Realm, stack: Stack
) -> None:
    assert not [
        client["clientId"] for client in realm.get("/clients") if client["implicitFlowEnabled"]
    ]
    flow = realm.settings()["directGrantFlow"]
    steps = realm.get(f"/authentication/flows/{flow.replace(' ', '%20')}/executions")
    assert [(step["providerId"], step["requirement"]) for step in steps] == [
        ("deny-access-authenticator", "REQUIRED")
    ]
    # Through the gateway, with Keycloak's own public client: refused, with one answer for an
    # account that exists, a wrong password, an unknown email and a disabled account.
    password = strong_password()
    email, _ = realm.create_user(password)
    disabled, disabled_id = realm.create_user(password)
    body = realm.get(f"/users/{disabled_id}")
    assert realm.call("PUT", f"/users/{disabled_id}", {**body, "enabled": False})[0] == 204
    answers = set()
    for name, secret in (
        (email, password),
        (email, "a wrong password"),
        (f"nobody-{secrets.token_hex(4)}@example.org", password),
        (disabled, password),
    ):
        answer = Browser(stack).client.post(
            f"{REALM_PATH}/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": name,
                "password": secret,
            },
        )
        assert answer.status_code in {400, 401}, answer.text
        assert "access_token" not in answer.text
        visible = re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", answer.text, flags=re.S)
        message = " ".join(visible.split())
        assert message, answer.text[:2000]
        assert "disabled" not in message.lower()
        answers.add((answer.status_code, message))
    assert len(answers) == 1, answers


def test_setting_a_redirect_other_than_the_exact_address_is_refused(browser: Browser) -> None:
    for redirect in (f"{CALLBACK}/other", f"{CALLBACK}?next=x", "https://elsewhere.example/cb"):
        page = browser.open(redirect=redirect)
        assert page.status_code == 400, redirect
        assert not page.headers.get("location")


def test_setting_the_client_secret_is_the_one_the_api_holds(realm: Realm, stack: Stack) -> None:
    client = realm.get("/clients?clientId=datalab")[0]
    secret = realm.get(f"/clients/{client['id']}/client-secret")["value"]
    assert secret == stack.secret("api/oidc_client_secret")


@pytest.mark.req("FR-WS-020")
def test_setting_the_administration_client_manages_users_only(realm: Realm, stack: Stack) -> None:
    """`datalab-admin` signs in with client credentials only, and its service account holds
    `manage-users` and `view-users` of this realm and nothing else (#57, decision 15)."""
    [client] = realm.get("/clients?clientId=datalab-admin")
    assert client["serviceAccountsEnabled"] is True
    flows = ("standardFlowEnabled", "implicitFlowEnabled", "directAccessGrantsEnabled")
    assert [client[flow] for flow in flows] == [False, False, False]
    secret = realm.get(f"/clients/{client['id']}/client-secret")["value"]
    assert secret == stack.secret("api/admin_client_secret")
    account = realm.get(f"/clients/{client['id']}/service-account-user")
    mappings = realm.get(f"/users/{account['id']}/role-mappings")
    held = {
        role["name"]
        for found in mappings.get("clientMappings", {}).values()
        for role in found["mappings"]
    }
    assert held == {"manage-users", "view-users"}
    assert {role["name"] for role in mappings.get("realmMappings", [])} <= {
        "default-roles-datalab",
        "offline_access",
        "uma_authorization",
    }


# Runs in the API's container: the API's own client creates an account and removes it again.
INVITE_SCRIPT: Final = """
import asyncio, json, ssl, sys
import httpx
from datalab_api.auth.accounts import BundledAccounts, temporary_password
from datalab_common.config import read_secret
from pathlib import Path

async def main():
    folder = Path("/run/secrets/datalab")
    trust = ssl.create_default_context(cafile=folder / "tls/ca.pem")
    async with httpx.AsyncClient(verify=trust, timeout=30) as http:
        accounts = BundledAccounts(http, read_secret(folder, "admin_client_secret"))
        subject = await accounts.create(sys.argv[1], "Invited Person", temporary_password())
        print(json.dumps({"subject": subject}))
        if sys.argv[2] == "remove":
            await accounts.remove(subject)

try:
    asyncio.run(main())
except Exception as error:
    print(json.dumps({"error": f"{type(error).__name__}: {error}"}))
"""


@pytest.mark.req("FR-WS-020")
def test_the_api_creates_an_account_that_must_change_its_password(
    realm: Realm, stack: Stack
) -> None:
    def invite(email: str, then: str) -> str:
        printed = stack.docker(
            "exec", f"{stack.project}-api-1", "python", "-c", INVITE_SCRIPT, email, then
        )
        answer = json.loads(printed.stdout.strip().splitlines()[-1])
        assert "error" not in answer, answer
        return str(answer["subject"])

    email = f"invited-{secrets.token_hex(4)}@example.org"
    subject = invite(email, "keep")
    found = realm.get(f"/users/{subject}")
    assert (found["email"], found["enabled"]) == (email, True)
    assert found["requiredActions"] == ["UPDATE_PASSWORD"]
    removed = invite(f"gone-{secrets.token_hex(4)}@example.org", "remove")
    assert realm.call("GET", f"/users/{removed}")[0] == 404


@pytest.mark.req("FR-WS-001")
def test_setting_the_administration_console_is_only_for_platform_administrators(
    realm: Realm, stack: Stack
) -> None:
    def console_token(email: str, password: str) -> str:
        browser = Browser(stack)
        answer = browser.sign_in(
            email, password, client_id="security-admin-console", redirect=CONSOLE
        )
        assert signed_in(answer, CONSOLE), answer.text[:500]
        return str(
            browser.token(answer, client_id="security-admin-console", redirect=CONSOLE)[
                "access_token"
            ]
        )

    password = strong_password()
    member, _ = realm.create_user(password)
    administrator, administrator_id = realm.create_user(password)
    realm.grant(administrator_id, "platform-admin")
    client = Browser(stack).client
    users = "/auth/admin/realms/datalab/users"
    refused = client.get(
        users, headers={"Authorization": f"Bearer {console_token(member, password)}"}
    )
    allowed = client.get(
        users, headers={"Authorization": f"Bearer {console_token(administrator, password)}"}
    )
    assert refused.status_code == 403
    assert allowed.status_code == 200
    assert client.get("/auth/admin/datalab/console/").status_code == 200


@pytest.mark.req("FR-WS-006")
def test_setting_company_single_sign_on_by_brokering(realm: Realm, browser: Browser) -> None:
    provider = {
        "alias": "test-provider",
        "displayName": "Test Company",
        "providerId": "oidc",
        "enabled": True,
        "firstBrokerLoginFlowAlias": "first broker login",
        "config": {
            "issuer": f"{ORIGIN}/auth/realms/test-provider",
            "authorizationUrl": f"{ORIGIN}/auth/realms/test-provider/protocol/openid-connect/auth",
            "tokenUrl": "https://keycloak:8443/auth/realms/test-provider/protocol/openid-connect/token",
            "clientId": "datalab",
            "clientSecret": "test-only",
            "clientAuthMethod": "client_secret_post",
            "syncMode": "IMPORT",
        },
    }
    assert realm.call("POST", "/identity-provider/instances", provider)[0] == 201
    try:
        page = browser.open()
        assert "Test Company" in page.text
        broker = realm.get("/identity-provider/instances/test-provider")
        assert broker["firstBrokerLoginFlowAlias"] == "first broker login"
    finally:
        realm.call("DELETE", "/identity-provider/instances/test-provider")


# --- Behaviour --------------------------------------------------------------------------


@pytest.mark.req("FR-WS-002")
def test_short_common_reused_or_email_passwords_are_refused(realm: Realm) -> None:
    first = strong_password()
    email, user = realm.create_user(first)
    for refused in ("too short", "1qaz2wsx3edc", "Q1W2E3R4T5Y6", email, "x" * 129):
        assert realm.set_password(user, refused) == 400, refused
    second, third = strong_password(), strong_password()
    assert realm.set_password(user, second) == 204
    assert realm.set_password(user, third) == 204
    # One of the last three.
    assert realm.set_password(user, first) == 400
    assert realm.set_password(user, "twelve chars") == 204


@pytest.mark.req("FR-WS-004")
@pytest.mark.req("T-NET-07")
def test_an_account_is_locked_after_five_failures_without_revealing_it(
    realm: Realm, stack: Stack
) -> None:
    password = strong_password()
    email, user = realm.create_user(password)
    for _ in range(5):
        assert SIGN_IN_ERROR in Browser(stack).sign_in(email, "a wrong password").text
    locked = Browser(stack).sign_in(email, password)
    assert not signed_in(locked)
    # The same message as for an email that does not exist.
    assert SIGN_IN_ERROR in locked.text
    status = realm.get(f"/attack-detection/brute-force/users/{user}")
    assert status["disabled"] is True
    assert status["numFailures"] == 5
    time.sleep(31)
    assert signed_in(Browser(stack).sign_in(email, password))


@pytest.mark.req("FR-WS-003")
def test_two_factor_with_a_one_time_code(realm: Realm, stack: Stack) -> None:
    password = strong_password()
    email, user = realm.create_user(password)
    body = realm.get(f"/users/{user}")
    body["requiredActions"] = ["CONFIGURE_TOTP"]
    assert realm.call("PUT", f"/users/{user}", body)[0] == 204
    browser = Browser(stack)
    setup = browser.sign_in(email, password)
    found = re.search(r'name="totpSecret"[^>]*value="([^"]+)"', setup.text) or re.search(
        r'value="([^"]+)"[^>]*name="totpSecret"', setup.text
    )
    assert found, setup.text[:3000]
    secret = html.unescape(found.group(1)).encode()
    configured = browser.submit(
        setup, {"totp": totp(secret), "totpSecret": found.group(1), "userLabel": "phone"}
    )
    assert signed_in(configured), configured.text[:2000]
    # From then on, the code is asked after the password.
    second = Browser(stack)
    asked = second.sign_in(email, password)
    assert 'name="otp"' in asked.text
    assert not signed_in(
        second.submit(asked, {"otp": "000000" if totp(secret) != "000000" else "111111"})
    )
    # A code is accepted once: the next one comes with the next 30-second period.
    time.sleep(30 - time.time() % 30 + 1)
    third = Browser(stack)
    assert signed_in(third.submit(third.sign_in(email, password), {"otp": totp(secret)}))


@pytest.mark.req("FR-WS-003")
def test_two_factor_can_be_made_mandatory_for_all_local_accounts(
    realm: Realm, stack: Stack
) -> None:
    action = realm.get("/authentication/required-actions/CONFIGURE_TOTP")
    try:
        assert (
            realm.call(
                "PUT",
                "/authentication/required-actions/CONFIGURE_TOTP",
                {**action, "defaultAction": True},
            )[0]
            == 204
        )
        password = strong_password()
        email, _ = realm.create_user(password)
        page = Browser(stack).sign_in(email, password)
        assert 'name="totpSecret"' in page.text
    finally:
        realm.call("PUT", "/authentication/required-actions/CONFIGURE_TOTP", action)


@pytest.mark.req("FR-WS-008")
def test_an_administrator_sets_a_temporary_password_changed_at_first_sign_in(
    realm: Realm, stack: Stack
) -> None:
    email, user = realm.create_user(strong_password())
    temporary = strong_password()
    assert realm.set_password(user, temporary, temporary=True) == 204
    browser = Browser(stack)
    page = browser.sign_in(email, temporary)
    assert 'name="password-new"' in page.text
    chosen = strong_password()
    done = browser.submit(page, {"password-new": chosen, "password-confirm": chosen})
    assert signed_in(done), done.text[:2000]
    assert signed_in(Browser(stack).sign_in(email, chosen))


# --- Accessibility of the themed pages -------------------------------------------------


def axe(page: str) -> list[dict[str, Any]]:
    node = shutil.which("node")
    assert node, "the accessibility check needs Node.js (just setup)"
    result = subprocess.run(  # noqa: S603 - the repository's own script
        [node, str(Path(__file__).parent / "accessibility" / "axe_page.mjs")],
        input=page,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        cwd=Path(__file__).parents[2],
    )
    return list(json.loads(result.stdout))


@pytest.mark.req("NFR-USE-002")
@pytest.mark.parametrize("locale", ["en", "fr"])
def test_the_themed_pages_pass_the_accessibility_check(
    realm: Realm, stack: Stack, locale: str
) -> None:
    sign_in = Browser(stack).open(locale=locale)
    email, user = realm.create_user(strong_password())
    temporary = strong_password()
    realm.set_password(user, temporary, temporary=True)
    change = Browser(stack).sign_in(email, temporary, locale=locale)
    assert 'name="password-new"' in change.text
    failed = Browser(stack).sign_in(email, "wrong password here", locale=locale)
    for page in (sign_in, change, failed):
        assert f'lang="{locale}"' in page.text
        assert axe(page.text) == [], page.url


THEME_CSS: Final = (
    Path(__file__).parents[2] / "images/keycloak/theme/datalab/login/resources/css/datalab.css"
)


def tokens(selector: str) -> dict[str, str]:
    text = THEME_CSS.read_text(encoding="utf-8")
    block = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", text)
    assert block, selector
    return dict(re.findall(r"(--[a-z-]+):\s*(#[0-9a-f]{6})", block.group(1)))


def contrast(first: str, second: str) -> float:
    def luminance(colour: str) -> float:
        channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.req("NFR-USE-002")
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_theme_colours_have_enough_contrast(theme: str) -> None:
    colours = tokens(":root")
    if theme == "dark":
        colours |= tokens(":root.pf-v5-theme-dark")
    text_pairs = [
        ("--text", "--bg-surface"),
        ("--text", "--bg-app"),
        ("--text-muted", "--bg-surface"),
        ("--accent", "--bg-surface"),
        ("--on-accent", "--accent"),
        ("--on-accent", "--accent-hover"),
        ("--danger", "--bg-surface"),
    ]
    for foreground, background in text_pairs:
        assert contrast(colours[foreground], colours[background]) >= 4.5, (foreground, background)
    for foreground, background in (
        ("--border-strong", "--bg-surface"),
        ("--focus-ring", "--bg-surface"),
    ):
        assert contrast(colours[foreground], colours[background]) >= 3, (foreground, background)


def realm_file(stack: Stack, tmp_path: Path, *environment: str) -> dict[str, Any]:
    """The realm file the identity server's entry point would import, with these variables."""
    secrets_folder = tmp_path / "secrets"
    secrets_folder.mkdir()
    for name, value in {
        "database_password": "unused",
        "admin_password": "unused",
        "oidc_client_secret": "unused",
        "admin_client_secret": "unused",
        "smtp_password": 'mail "password" \\ with quotes',
    }.items():
        (secrets_folder / name).write_text(value, encoding="utf-8")
        (secrets_folder / name).chmod(0o644)
    options = [part for item in ("DL_HOSTNAME=localhost", *environment) for part in ("-e", item)]
    printed = stack.docker(
        "run",
        "--rm",
        "--read-only",
        "--network",
        "none",
        *options,
        "-v",
        f"{secrets_folder}:/run/secrets/datalab:ro",
        "datalab/keycloak:dev",
        "realm",
    )
    return dict(json.loads(printed.stdout))


@pytest.mark.req("FR-WS-008")
def test_setting_password_reset_by_email_link_with_a_mail_server(
    stack: Stack, tmp_path: Path
) -> None:
    configured = realm_file(
        stack,
        tmp_path,
        "DL_SMTP_URL=smtp://datalab%40example.org@mail.example.org?from=datalab%40example.org",
    )
    assert configured["resetPasswordAllowed"] is True
    assert configured["actionTokenGeneratedByUserLifespan"] == 1800
    assert configured["smtpServer"] == {
        "host": "mail.example.org",
        "port": "587",
        "from": "datalab@example.org",
        "ssl": "false",
        "starttls": "true",
        "auth": "true",
        "user": "datalab@example.org",
        "password": 'mail "password" \\ with quotes',
    }
    (tmp_path / "none").mkdir()
    without = realm_file(stack, tmp_path / "none")
    assert without["resetPasswordAllowed"] is False
    assert without["smtpServer"] == {}
    (tmp_path / "plus").mkdir()
    plus = realm_file(
        stack,
        tmp_path / "plus",
        "DL_SMTP_URL=smtps://mail.example.org?from=noreply+dl%40example.org",
    )
    assert plus["smtpServer"]["from"] == "noreply+dl@example.org"


def test_the_identity_server_does_not_start_without_its_secrets(
    stack: Stack, tmp_path: Path
) -> None:
    folder = tmp_path / "secrets"
    folder.mkdir()
    for name in ("database_password", "admin_password"):
        (folder / name).write_text("unused", encoding="utf-8")
        (folder / name).chmod(0o644)
    started = stack.docker(
        "run",
        "--rm",
        "--read-only",
        "--network",
        "none",
        "-e",
        "DL_HOSTNAME=localhost",
        "-v",
        f"{folder}:/run/secrets/datalab:ro",
        "datalab/keycloak:dev",
        "realm",
        check=False,
    )
    assert started.returncode == 2
    assert "secret oidc_client_secret cannot be read" in started.stderr
    assert started.stdout == ""


@pytest.mark.req("FR-WS-003")
def test_recovery_codes_are_issued_and_each_works_once(realm: Realm, stack: Stack) -> None:
    password = strong_password()
    email, user = realm.create_user(password)
    body = realm.get(f"/users/{user}")
    body["requiredActions"] = ["CONFIGURE_RECOVERY_AUTHN_CODES"]
    assert realm.call("PUT", f"/users/{user}", body)[0] == 204
    browser = Browser(stack)
    shown = browser.sign_in(email, password)
    codes = re.findall(
        r"<li>\s*(?:<span>[^<]*</span>)?\s*([0-9a-zA-Z]{4,}(?:-[0-9a-zA-Z]+)*)\s*</li>", shown.text
    )
    assert len(codes) == 12, shown.text[:3000]
    hidden = dict(
        re.findall(r'<input type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', shown.text)
    )
    saved = browser.submit(shown, {**hidden, "userLabel": "printed"})
    assert signed_in(saved), saved.text[:2000]

    def with_code(code: str) -> bool:
        attempt = Browser(stack)
        asked = attempt.sign_in(email, password)
        assert 'name="recoveryCodeInput"' in asked.text, asked.text[:2000]
        return signed_in(attempt.submit(asked, {"recoveryCodeInput": code}))

    assert with_code(codes[0])
    assert not with_code(codes[0])
    assert with_code(codes[1])


@pytest.mark.req("NFR-USE-002")
def test_the_first_administrator_page_passes_the_accessibility_check(first_run: FirstRun) -> None:
    assert axe(first_run.offered.text) == []
    assert axe(first_run.wrong_code.text) == []


# --- WP-M1-07: the API service signs in through the identity server -------------------------


def datalab_query(stack: Stack, sql: str, email: str) -> str:
    """A query of DataLab's own database about one email, as PostgreSQL's administrator, inside
    its container; the email is the psql variable `:'email'` of the query."""
    return stack.docker(
        "exec",
        "-i",
        f"{stack.project}-postgres-1",
        "psql",
        "-U",
        "postgres",
        "-d",
        "datalab",
        "-tA",
        "-v",
        f"email={email}",
        stdin=sql,
    ).stdout.strip()


def api_sign_in(stack: Stack, email: str, password: str, return_to: str = "/") -> Browser:
    browser = Browser(stack)
    started = browser.client.get("/api/v1/auth/start", params={"return_to": return_to})
    assert started.status_code == 302, started.text
    assert started.headers["location"].startswith(
        f"{ORIGIN}{REALM_PATH}/protocol/openid-connect/auth?"
    )
    page = browser.client.get(started.headers["location"])
    answer = browser.submit(page, {"username": email, "password": password})
    assert signed_in(answer), answer.text[:2000]
    back = browser.client.get(answer.headers["location"])
    assert back.status_code == 302, back.text
    assert back.headers["location"] == return_to
    return browser


@pytest.mark.req("FR-WS-001")
@pytest.mark.req("FR-WS-005")
def test_sign_in_through_the_identity_server(realm: Realm, stack: Stack) -> None:
    password = strong_password()
    email, user_id = realm.create_user(password)
    browser = api_sign_in(stack, email, password, "/workspaces")
    cookie = browser.client.cookies.get("__Host-dl_session")
    assert cookie
    rows = datalab_query(
        stack, "SELECT subject, origin FROM \"user\" WHERE email = :'email'", email
    )
    assert rows == f"{user_id}|local"
    profile = browser.client.get("/api/v1/me")
    assert profile.status_code == 200, profile.text
    assert profile.json()["email"] == email
    assert [item["is_personal"] for item in profile.json()["workspaces"]] == [True]
    # Signing out with the forgery token from the page's cookie.
    csrf = browser.client.cookies.get("__Host-dl_csrf") or ""
    out = browser.client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN, "X-DL-CSRF": csrf})
    assert out.status_code == 200, out.text
    # A second sign-in of the same person reuses the user.
    api_sign_in(stack, email, password)
    assert (
        datalab_query(stack, "SELECT count(*) FROM \"user\" WHERE email = :'email'", email) == "1"
    )
    assert (
        datalab_query(
            stack,
            'SELECT count(*) FROM session s JOIN "user" u ON u.id = s.user_id '
            "WHERE u.email = :'email'",
            email,
        )
        == "2"
    )


@pytest.mark.req("FR-WS-005")
@pytest.mark.req("T-NET-09")
def test_after_signing_out_the_identity_server_asks_for_the_password_again(
    realm: Realm, stack: Stack
) -> None:
    password = strong_password()
    email, _user_id = realm.create_user(password)
    browser = api_sign_in(stack, email, password)
    csrf = browser.client.cookies.get("__Host-dl_csrf") or ""
    out = browser.client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN, "X-DL-CSRF": csrf})
    assert out.status_code == 200, out.text
    location = out.json()["location"]
    assert location.startswith(f"{ORIGIN}{REALM_PATH}/protocol/openid-connect/logout?"), location
    # The identity server ends its session and sends the browser to the signed-out page.
    ended = browser.client.get(location)
    assert ended.status_code == 302, ended.text[:2000]
    assert ended.headers["location"] == f"{ORIGIN}/signed-out"
    # "Sign in" again: the identity server shows its password form, it does not sign anyone in.
    started = browser.client.get("/api/v1/auth/start")
    assert started.status_code == 302, started.text
    page = browser.client.get(started.headers["location"])
    assert not signed_in(page), page.headers.get("location")
    assert page.status_code == 200
    assert 'name="password"' in page.text


@pytest.mark.req("FR-WS-001")
def test_a_platform_administrator_of_the_realm_is_one_in_datalab(
    realm: Realm, stack: Stack
) -> None:
    password = strong_password()
    email, user_id = realm.create_user(password)
    realm.grant(user_id, "platform-admin")
    api_sign_in(stack, email, password)
    assert (
        datalab_query(stack, "SELECT is_platform_admin FROM \"user\" WHERE email = :'email'", email)
        == "t"
    )
    member, _ = realm.create_user(password)
    api_sign_in(stack, member, password)
    assert (
        datalab_query(
            stack, "SELECT is_platform_admin FROM \"user\" WHERE email = :'email'", member
        )
        == "f"
    )


@pytest.mark.req("FR-WS-003")
def test_a_session_opened_with_a_one_time_code_says_so(realm: Realm, stack: Stack) -> None:
    password = strong_password()
    email, user = realm.create_user(password)
    body = realm.get(f"/users/{user}")
    body["requiredActions"] = ["CONFIGURE_TOTP"]
    assert realm.call("PUT", f"/users/{user}", body)[0] == 204
    browser = Browser(stack)
    started = browser.client.get("/api/v1/auth/start")
    setup = browser.submit(
        browser.client.get(started.headers["location"]), {"username": email, "password": password}
    )
    found = re.search(r'name="totpSecret"[^>]*value="([^"]+)"', setup.text) or re.search(
        r'value="([^"]+)"[^>]*name="totpSecret"', setup.text
    )
    assert found, setup.text[:2000]
    secret = html.unescape(found.group(1)).encode()
    answer = browser.submit(
        setup, {"totp": totp(secret), "totpSecret": found.group(1), "userLabel": "phone"}
    )
    assert signed_in(answer), answer.text[:2000]
    assert browser.client.get(answer.headers["location"]).status_code == 302
    # The next sign-in asks for the code after the password; its session says so.
    time.sleep(30 - time.time() % 30 + 1)
    again = Browser(stack)
    started = again.client.get("/api/v1/auth/start")
    asked = again.submit(
        again.client.get(started.headers["location"]), {"username": email, "password": password}
    )
    assert 'name="otp"' in asked.text
    answer = again.submit(asked, {"otp": totp(secret)})
    assert signed_in(answer), answer.text[:2000]
    assert again.client.get(answer.headers["location"]).status_code == 302
    two_factor = datalab_query(
        stack,
        'SELECT s.two_factor FROM session s JOIN "user" u ON u.id = s.user_id '
        "WHERE u.email = :'email' ORDER BY s.created_at",
        email,
    )
    assert two_factor.split() == ["f", "t"]


def test_the_realm_uses_the_host_name_in_lower_case(stack: Stack, tmp_path: Path) -> None:
    """The API service lower-cases DL_HOSTNAME; the identity server's issuer and the client's
    redirect address must match it exactly."""
    found = realm_file(stack, tmp_path, "DL_HOSTNAME=DataLab.Corp.Example")
    client = found["clients"][0]
    assert client["redirectUris"] == ["https://${DL_HOSTNAME}/api/v1/auth/callback"]
    # The entry point up to the start, which is replaced by printing what it would start with.
    until_start = (
        'sed \'s/^exec .*/echo "$KC_HOSTNAME $DL_HOSTNAME"; exit 0/;'
        " s/^printf .*import.*//; s/^mkdir .*//' /opt/keycloak/bin/datalab-keycloak | bash"
    )
    printed = stack.docker(
        "run",
        "--rm",
        "--read-only",
        "--network",
        "none",
        "-e",
        "DL_HOSTNAME=DataLab.Corp.Example",
        "--entrypoint",
        "bash",
        "-v",
        f"{tmp_path / 'secrets'}:/run/secrets/datalab:ro",
        "datalab/keycloak:dev",
        "-c",
        until_start,
    )
    assert printed.stdout.split() == ["https://datalab.corp.example/auth", "datalab.corp.example"]
