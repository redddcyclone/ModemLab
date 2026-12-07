"""ModemLab configuration loader."""

import os
try:
    import tomllib
except ImportError:
    import tomli as tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SOFTWARE_BACKENDS = frozenset((
    "dmodem", "v90modem", "binmodem", "libv90modem",
))
RESERVED_ORIGINATORS = SOFTWARE_BACKENDS | {"manual"}


def originator_kind(config, name):
    if (
        name in RESERVED_ORIGINATORS
        and name in config.get("modems", {})
    ):
        raise ValueError(
            f"Physical modem name is reserved: {name}"
        )
    if name == "manual":
        return "manual"
    if name in SOFTWARE_BACKENDS:
        return "software"
    return "physical"



def project_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def config_path():
    return project_path(
        os.environ.get(
            "MODEMLAB_CONFIG",
            "config/lab.local.toml",
        )
    )


def load_config():
    path = config_path()

    if not path.is_file():
        raise FileNotFoundError(
            f"Configuration not found: {path}"
        )

    with path.open("rb") as file:
        return tomllib.load(file)



def dial_number(config, server, explicit=None):
    """Resolve physical dial strings independently of SIP extensions."""

    suffix = config.get("testing", {}).get("dial_suffix", "")

    if suffix not in ("", "#"):
        raise ValueError('dial_suffix must be "" or "#"')

    if explicit is not None:
        return str(explicit)

    number = str(config["servers"][server]["extension"])

    if suffix and not number.endswith(suffix):
        number += suffix

    return number


def artifact_dir(config):
    override = os.environ.get("MODEMLAB_ARTIFACT_DIR")

    if override:
        return project_path(override)

    return project_path(
        config.get("lab", {}).get(
            "artifact_dir", "artifacts"
        )
    )


def modem_config(config, name):
    if name in RESERVED_ORIGINATORS:
        raise ValueError(f"Reserved physical modem name: {name}")
    modems = config.get("modems", {})

    if name not in modems:
        raise ValueError(f"Unknown modem: {name}")

    return modems[name]
