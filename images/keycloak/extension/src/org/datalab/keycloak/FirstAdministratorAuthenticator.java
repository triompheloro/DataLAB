// SPDX-License-Identifier: AGPL-3.0-or-later
package org.datalab.keycloak;

import jakarta.ws.rs.core.MultivaluedMap;
import jakarta.ws.rs.core.Response;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Locale;
import java.util.Map;
import org.keycloak.authentication.AuthenticationFlowContext;
import org.keycloak.authentication.Authenticator;
import org.keycloak.forms.login.LoginFormsProvider;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.RealmModel;
import org.keycloak.models.RoleModel;
import org.keycloak.models.UserModel;
import org.keycloak.models.UserCredentialModel;
import org.keycloak.policy.PasswordPolicyManagerProvider;
import org.keycloak.policy.PolicyError;
import org.keycloak.util.JsonSerialization;
import org.keycloak.utils.EmailValidationUtil;

/**
 * Creates the first platform administrator, once, with the setup code printed by `datalab
 * install` (authentication.md, "First administrator"; SCR-SHELL-01, "First run").
 *
 * <p>While the realm has no user and no first administrator was created, the sign-in page is
 * replaced by a form asking for the setup code, an email and a password. The code is compared
 * with the SHA-256 kept in the identity server's secrets folder, with its expiry (at most 24
 * hours). Once an administrator exists, the step lets the flow go on to the usual sign-in: there
 * is no default account (NFR-SEC-035) and the code never works again.
 */
public final class FirstAdministratorAuthenticator implements Authenticator {

  static final String DONE = "datalab.firstAdministrator";
  static final String ROLE = "platform-admin";
  static final String FORM = "datalab-first-administrator.ftl";

  private final Path setupFile;

  FirstAdministratorAuthenticator(Path setupFile) {
    this.setupFile = setupFile;
  }

  @Override
  public void authenticate(AuthenticationFlowContext context) {
    if (!open(context.getSession(), context.getRealm())) {
      context.attempted();
      return;
    }
    context.challenge(form(context, null, ""));
  }

  @Override
  public void action(AuthenticationFlowContext context) {
    KeycloakSession session = context.getSession();
    RealmModel realm = context.getRealm();
    if (!open(session, realm)) {
      context.attempted();
      return;
    }
    MultivaluedMap<String, String> fields = context.getHttpRequest().getDecodedFormParameters();
    String code = value(fields, "setupCode").replace("-", "").replace(" ", "").toUpperCase(Locale.ROOT);
    String email = value(fields, "email").trim().toLowerCase(Locale.ROOT);
    String password = value(fields, "password");
    String first = value(fields, "firstName").trim();
    String last = value(fields, "lastName").trim();
    Problem error = problem(session, code, email, password, value(fields, "password-confirm"));
    if (error == null && (first.isEmpty() || last.isEmpty())) {
      error = new Problem("missingNameMessage");
    }
    if (error != null) {
      context.challenge(form(context, error, email));
      return;
    }
    UserModel user = session.users().addUser(realm, email);
    user.setEmail(email);
    user.setFirstName(first);
    user.setLastName(last);
    user.setEmailVerified(true);
    user.setEnabled(true);
    user.credentialManager().updateCredential(UserCredentialModel.password(password, false));
    RoleModel role = realm.getRole(ROLE);
    if (role == null) {
      throw new IllegalStateException("the realm has no role " + ROLE);
    }
    user.grantRole(role);
    realm.setAttribute(DONE, "true");
    context.getEvent().user(user).detail("datalab_first_administrator", "true");
    context.setUser(user);
    context.success();
  }

  /** A message of the sign-in pages, with its parameters. */
  record Problem(String key, Object... parameters) {}

  /** What is wrong with the form, or null. */
  private Problem problem(
      KeycloakSession session, String code, String email, String password, String confirmation) {
    Setup setup = setup();
    if (setup == null || Instant.now().getEpochSecond() >= setup.expires()) {
      return new Problem("datalabSetupCodeExpired");
    }
    if (!MessageDigest.isEqual(sha256(code), setup.digest())) {
      return new Problem("datalabSetupCodeInvalid");
    }
    if (!EmailValidationUtil.isValidEmail(email)) {
      return new Problem("invalidEmailMessage");
    }
    if (!password.equals(confirmation)) {
      return new Problem("notMatchPasswordMessage");
    }
    PolicyError policy =
        session.getProvider(PasswordPolicyManagerProvider.class).validate(email, password);
    return policy == null ? null : new Problem(policy.getMessage(), policy.getParameters());
  }

  private static boolean open(KeycloakSession session, RealmModel realm) {
    return !"true".equals(realm.getAttribute(DONE)) && session.users().getUsersCount(realm) == 0;
  }

  private static Response form(AuthenticationFlowContext context, Problem error, String email) {
    LoginFormsProvider form = context.form().setAttribute("email", email);
    if (error != null) {
      form.setError(error.key(), error.parameters());
    }
    return form.createForm(FORM);
  }

  private static String value(MultivaluedMap<String, String> fields, String name) {
    String found = fields.getFirst(name);
    return found == null ? "" : found;
  }

  record Setup(byte[] digest, long expires) {}

  /** The setup code's digest and expiry, or null when there is none or it cannot be read. */
  Setup setup() {
    try {
      Map<?, ?> content = JsonSerialization.readValue(Files.readAllBytes(setupFile), Map.class);
      Object digest = content.get("sha256");
      Object expires = content.get("expires");
      if (!(digest instanceof String text) || !(expires instanceof Number time)) {
        return null;
      }
      return new Setup(HexFormat.of().parseHex(text), time.longValue());
    } catch (NoSuchFileException missing) {
      return null;
    } catch (IOException | IllegalArgumentException unreadable) {
      return null;
    }
  }

  static byte[] sha256(String text) {
    try {
      return MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
    } catch (NoSuchAlgorithmException impossible) {
      throw new IllegalStateException(impossible);
    }
  }

  @Override
  public boolean requiresUser() {
    return false;
  }

  @Override
  public boolean configuredFor(KeycloakSession session, RealmModel realm, UserModel user) {
    return true;
  }

  @Override
  public void setRequiredActions(KeycloakSession session, RealmModel realm, UserModel user) {}

  @Override
  public void close() {}
}
