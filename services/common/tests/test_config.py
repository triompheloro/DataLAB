# SPDX-License-Identifier: AGPL-3.0-or-later
import dataclasses
import pickle
from pathlib import Path

import pytest
from datalab_common import config
from datalab_common.config import ConfigurationError, ServiceSettings, env

pytestmark = pytest.mark.req("NFR-OPS-003")

PLANTED = "s3cr3t-Planted-Value"


@dataclasses.dataclass(frozen=True)
class Required:
    hostname: str = dataclasses.field(
        metadata=env("DL_HOSTNAME", parse=str, default=None, doc="Public host name")
    )
    port: int = dataclasses.field(
        metadata=env("DL_HTTP_PORT", parse=config.port, default="8000", doc="Port")
    )


def test_defaults_apply_when_nothing_is_set() -> None:
    settings = config.load(ServiceSettings, {})
    assert settings == ServiceSettings(
        log_level="info",
        http_port=8000,
        metrics_port=9100,
        bind_name="",
        secrets_path=Path("/run/secrets/datalab"),
        internal_tls=True,
    )


def test_environment_values_are_parsed() -> None:
    settings = config.load(
        ServiceSettings, {"DL_LOG_LEVEL": "WARNING", "DL_HTTP_PORT": "8080", "OTHER": "x"}
    )
    assert (settings.log_level, settings.http_port) == ("warning", 8080)


def test_a_missing_required_value_is_refused_naming_the_variable() -> None:
    with pytest.raises(ConfigurationError) as raised:
        config.load(Required, {})
    assert raised.value.problems == ["DL_HOSTNAME: required, not set (Public host name)"]


def test_an_invalid_value_is_refused_naming_the_variable_without_echoing_it() -> None:
    with pytest.raises(ConfigurationError) as raised:
        config.load(ServiceSettings, {"DL_HTTP_PORT": PLANTED, "DL_LOG_LEVEL": PLANTED})
    message = str(raised.value)
    assert raised.value.problems == [
        "DL_LOG_LEVEL: must be one of debug, info, warning, error",
        "DL_HTTP_PORT: must be a port number from 1 to 65535",
    ]
    assert PLANTED not in message
    assert PLANTED.lower() not in message


@pytest.mark.parametrize("raw", ["0", "65536", "-1", "80.5", "", "\u00b2", "\uff18\uff10"])
def test_ports_outside_the_range_are_refused(raw: str) -> None:
    with pytest.raises(ConfigurationError, match="DL_HTTP_PORT"):
        config.load(ServiceSettings, {"DL_HTTP_PORT": raw})


def test_a_relative_path_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="DL_SECRETS_PATH: must be an absolute path"):
        config.load(ServiceSettings, {"DL_SECRETS_PATH": "secrets"})


def test_the_metrics_port_must_differ_from_the_http_port() -> None:
    with pytest.raises(ConfigurationError, match="DL_METRICS_PORT: must differ"):
        config.load(ServiceSettings, {"DL_HTTP_PORT": "9100"})


def test_values_are_read_from_the_configuration_file(tmp_path: Path) -> None:
    file = tmp_path / "datalab.env"
    file.write_text(
        "# comment\n\nDL_LOG_LEVEL=\"debug\"\nexport DL_HTTP_PORT = 8081\nDL_METRICS_PORT='9200'\n",
        encoding="utf-8",
    )
    settings = config.load(ServiceSettings, {"DL_CONFIG_FILE": str(file)})
    assert (settings.log_level, settings.http_port, settings.metrics_port) == ("debug", 8081, 9200)


def test_the_environment_overrides_the_file(tmp_path: Path) -> None:
    file = tmp_path / "datalab.env"
    file.write_text("DL_HTTP_PORT=8081\n", encoding="utf-8")
    settings = config.load(ServiceSettings, {"DL_CONFIG_FILE": str(file), "DL_HTTP_PORT": "8082"})
    assert settings.http_port == 8082


def test_a_malformed_file_line_is_reported_by_number_not_content(tmp_path: Path) -> None:
    file = tmp_path / "datalab.env"
    file.write_text(f"DL_HTTP_PORT=8081\n{PLANTED}\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as raised:
        config.load(ServiceSettings, {"DL_CONFIG_FILE": str(file)})
    assert raised.value.problems == ["DL_CONFIG_FILE: line 2 is not NAME=value"]


def test_an_unreadable_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="DL_CONFIG_FILE: the file cannot be read"):
        config.load(ServiceSettings, {"DL_CONFIG_FILE": str(tmp_path / "missing.env")})


def test_every_field_must_declare_its_variable() -> None:
    @dataclasses.dataclass
    class Undeclared:
        name: str

    with pytest.raises(TypeError, match="not declared with env"):
        config.variables(Undeclared)


def test_secrets_are_read_from_the_secrets_volume(tmp_path: Path) -> None:
    (tmp_path / "smtp_password").write_text(PLANTED + "\n", encoding="utf-8")
    secret = config.read_secret(tmp_path, "smtp_password")
    assert secret.reveal() == PLANTED


def test_a_secret_never_prints_its_value(tmp_path: Path) -> None:
    secret = config.SecretValue(PLANTED)
    assert PLANTED not in f"{secret} {secret!r} {[secret]}"
    with pytest.raises(TypeError, match="not serialised"):
        pickle.dumps(secret)


@pytest.mark.parametrize("name", ["../etc/passwd", "Upper", "", ".hidden"])
def test_a_secret_name_outside_the_pattern_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(config.SecretError, match="lower case"):
        config.read_secret(tmp_path, name)


def test_a_missing_or_empty_secret_is_reported_by_name(tmp_path: Path) -> None:
    with pytest.raises(config.SecretError, match="'absent' cannot be read"):
        config.read_secret(tmp_path, "absent")
    (tmp_path / "empty").write_text("\n", encoding="utf-8")
    with pytest.raises(config.SecretError, match="'empty' is empty"):
        config.read_secret(tmp_path, "empty")


def test_a_configuration_file_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    file = tmp_path / "datalab.env"
    file.write_bytes(b"DL_HTTP_PORT=\xff\xfe\n")
    with pytest.raises(ConfigurationError, match="DL_CONFIG_FILE: the file is not UTF-8"):
        config.load(ServiceSettings, {"DL_CONFIG_FILE": str(file)})


def test_a_parser_failure_is_reported_without_its_message() -> None:
    def fragile(raw: str) -> int:
        return int(raw)  # raises ValueError with the value in its message

    @dataclasses.dataclass(frozen=True)
    class Fragile:
        count: int = dataclasses.field(
            metadata=env("DL_COUNT", parse=fragile, default=None, doc="A count")
        )

    with pytest.raises(ConfigurationError) as raised:
        config.load(Fragile, {"DL_COUNT": PLANTED})
    assert raised.value.problems == ["DL_COUNT: invalid value"]


def test_a_secret_name_with_a_trailing_newline_is_refused(tmp_path: Path) -> None:
    with pytest.raises(config.SecretError):
        config.read_secret(tmp_path, "smtp_password\n")


def test_internal_tls_is_on_or_off() -> None:
    assert config.load(ServiceSettings, {"DL_INTERNAL_TLS": "off"}).internal_tls is False
    with pytest.raises(ConfigurationError, match="DL_INTERNAL_TLS: must be on or off"):
        config.load(ServiceSettings, {"DL_INTERNAL_TLS": "yes"})
