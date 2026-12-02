"""ModemLab configuration loader."""

import os
try:
    import tomllib
except ImportError:
    import tomli as tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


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
    modems = config.get("modems", {})

    if name not in modems:
        raise ValueError(f"Unknown modem: {name}")

    return modems[name]
