# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typed configuration from environment variables or one file (NFR-OPS-003).

A service declares its settings as a frozen dataclass whose fields carry `env()` metadata.
`load()` reads them from the environment, falling back to the file named by `DL_CONFIG_FILE`
(the `datalab.env` format: `NAME=value` lines, `#` comments), then to the documented default.
Every problem is reported at once, naming the variable and never echoing its value, and the
service refuses to start.

Secrets are not configuration (secrets-and-crypto.md, "Handling rules for secrets", rule 6): they
are files of the secrets volume, read with `read_secret()`.
"""

import dataclasses
import hmac
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

CONFIG_FILE_VARIABLE: Final = "DL_CONFIG_FILE"
SECRET_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,99}")
LINE = re.compile(r"\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*")
LOG_LEVELS: Final = ("debug", "info", "warning", "error")


class ConfigurationError(Exception):
    """The configuration is invalid; `problems` names each variable and what is expected."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


class InvalidValueError(ValueError):
    """Raised by a parser. Its message says what is expected and never contains the value."""


@dataclasses.dataclass(frozen=True, slots=True)
class Variable:
    name: str
    default: str | None
    description: str
    parse: Callable[[str], object]


def env(
    name: str, *, parse: Callable[[str], object], default: str | None, doc: str
) -> dict[str, Variable]:
    """Field metadata declaring the variable a setting is read from:
    `port: int = field(metadata=env("DL_HTTP_PORT", parse=port, default="8000", doc="..."))`."""
    return {"variable": Variable(name=name, default=default, description=doc, parse=parse)}


def variables(settings: type[DataclassInstance]) -> list[Variable]:
    """The variables a settings class reads, in declaration order (for the example file)."""
    found = []
    for field in dataclasses.fields(settings):
        if not isinstance(declared := field.metadata.get("variable"), Variable):
            raise TypeError(f"{settings.__name__}.{field.name} is not declared with env()")
        found.append(declared)
    return found


def read_file(path: Path) -> dict[str, str]:
    """Parse a `datalab.env` file. A malformed line is reported by number, never by content."""
    values: dict[str, str] = {}
    problems = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not (match := LINE.fullmatch(line)):
            problems.append(f"{CONFIG_FILE_VARIABLE}: line {number} is not NAME=value")
            continue
        name, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    if problems:
        raise ConfigurationError(problems)
    return values


def load[T: DataclassInstance](settings: type[T], environ: Mapping[str, str] | None = None) -> T:
    """Read, validate and return the settings, or raise ConfigurationError."""
    environ = os.environ if environ is None else environ
    source: dict[str, str] = {}
    if file_name := environ.get(CONFIG_FILE_VARIABLE):
        try:
            source = read_file(Path(file_name))
        except OSError:
            raise ConfigurationError([f"{CONFIG_FILE_VARIABLE}: the file cannot be read"]) from None
        except UnicodeDecodeError:
            raise ConfigurationError([f"{CONFIG_FILE_VARIABLE}: the file is not UTF-8"]) from None
    source.update(environ)

    values: dict[str, object] = {}
    problems = []
    for field, declared in zip(dataclasses.fields(settings), variables(settings), strict=True):
        raw = source.get(declared.name, declared.default)
        if raw is None:
            problems.append(f"{declared.name}: required, not set ({declared.description})")
            continue
        try:
            values[field.name] = declared.parse(raw)
        except InvalidValueError as error:
            problems.append(f"{declared.name}: {error}")
        except Exception:  # any other parser failure; its message may contain the value
            problems.append(f"{declared.name}: invalid value")
    if problems:
        raise ConfigurationError(problems)
    return settings(**values)


# Parsers. Their messages describe what is expected; they never include the value received.


def port(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 65535:
        raise InvalidValueError("must be a port number from 1 to 65535")
    return int(raw)


def log_level(raw: str) -> str:
    if raw.lower() not in LOG_LEVELS:
        raise InvalidValueError(f"must be one of {', '.join(LOG_LEVELS)}")
    return raw.lower()


def on_off(raw: str) -> bool:
    if raw not in {"on", "off"}:
        raise InvalidValueError("must be on or off")
    return raw == "on"


def absolute_path(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise InvalidValueError("must be an absolute path")
    return path


class SecretValue:
    """A secret. It prints, logs and serialises as a marker; `reveal()` gives the value. Two
    secrets compare in constant time, and a secret cannot be hashed (so it cannot be a dict key
    or a set member by accident)."""

    __slots__ = ("_value",)
    __hash__ = None  # type: ignore[assignment]  # deliberately not hashable

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretValue('[redacted]')"

    def __str__(self) -> str:
        return "[redacted]"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SecretValue):
            return NotImplemented
        return hmac.compare_digest(self._value.encode("utf-8"), other._value.encode("utf-8"))

    def __reduce__(self) -> tuple[object, ...]:
        raise TypeError("a secret is not serialised")

    @classmethod
    def __get_pydantic_core_schema__(cls, source: object, handler: object) -> object:
        """In a Pydantic model, a secret is read from a string (in JSON too) and serialised as
        the marker. A model taking one sets `hide_input_in_errors=True`, so that a validation
        error never carries the value."""
        from pydantic_core import core_schema

        return core_schema.no_info_plain_validator_function(
            cls._from_input,
            serialization=core_schema.plain_serializer_function_ser_schema(lambda _: "[redacted]"),
        )

    @classmethod
    def _from_input(cls, value: object) -> SecretValue:
        if isinstance(value, SecretValue):
            return value
        if isinstance(value, str):
            return cls(value)
        raise ValueError("a secret is text")


class SecretError(Exception):
    """A secret file is missing or unreadable. The message names the file, never the content."""


def read_secret(folder: Path, name: str) -> SecretValue:
    """Read the secret `name` from the secrets volume mounted at `folder`."""
    if not SECRET_NAME.fullmatch(name):
        raise SecretError("a secret name is lower case letters, digits, '_', '.' and '-'")
    try:
        text = (folder / name).read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        raise SecretError(f"secret '{name}' cannot be read from the secrets volume") from None
    # A trailing newline is how editors save files; it is not part of the secret.
    value = text.removesuffix("\n").removesuffix("\r")
    if not value:
        raise SecretError(f"secret '{name}' is empty")
    return SecretValue(value)


@dataclasses.dataclass(frozen=True, slots=True)
class ServiceSettings:
    """Settings every service reads."""

    log_level: str = dataclasses.field(
        metadata=env(
            "DL_LOG_LEVEL",
            parse=log_level,
            default="info",
            doc="Lowest level written to the logs: debug, info, warning or error",
        )
    )
    http_port: int = dataclasses.field(
        metadata=env(
            "DL_HTTP_PORT",
            parse=port,
            default="8000",
            doc="Port of the service's HTTP interface inside its container",
        )
    )
    metrics_port: int = dataclasses.field(
        metadata=env(
            "DL_METRICS_PORT",
            parse=port,
            default="9100",
            doc="Internal port serving Prometheus metrics; never published by the gateway",
        )
    )
    bind_name: str = dataclasses.field(
        metadata=env(
            "DL_BIND_NAME",
            parse=str,
            default="",
            doc="The service's own name on the internal network (its Compose service name); the "
            "HTTP and metrics listeners bind its address there and the loopback, never every "
            "interface. The service does not start if the name gives no address of its container; "
            "`loopback` listens on the loopback only, for development and tests outside a "
            "container",
        )
    )
    secrets_path: Path = dataclasses.field(
        metadata=env(
            "DL_SECRETS_PATH",
            parse=absolute_path,
            default="/run/secrets/datalab",
            doc="Where the secrets volume is mounted",
        )
    )
    internal_tls: bool = dataclasses.field(
        metadata=env(
            "DL_INTERNAL_TLS",
            parse=on_off,
            default="on",
            doc="on: services speak TLS 1.3 to each other with certificates of the installation's "
            "private authority; off only for development and tests",
        )
    )

    def __post_init__(self) -> None:
        if self.http_port == self.metrics_port:
            raise ConfigurationError(["DL_METRICS_PORT: must differ from DL_HTTP_PORT"])
