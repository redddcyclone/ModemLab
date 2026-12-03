"""Load reusable AT profiles without machine-specific settings."""

import re
from pathlib import Path

from configuration import ROOT, tomllib
from post_call_diagnostics import validate_diagnostic_commands


PROFILE_DIR = ROOT / "config/profiles"

ALLOWED_KEYS = {
    "description",
    "requires_rtscts",
    "reset_commands",
    "init_commands",
    "mode_commands",
    "diagnostic_commands",
}


def validate_commands(commands):
    if not isinstance(commands, list):
        raise ValueError(
            "AT command sequence must be an array"
        )

    for command in commands:
        if (
            not isinstance(command, str)
            or not command.upper().startswith("AT")
            or any(
                ord(char) < 32 or ord(char) > 126
                for char in command
            )
        ):
            raise ValueError(
                f"Invalid AT command: {command!r}"
            )

    return list(commands)


def validate_modes(modes):
    if not isinstance(modes, dict):
        raise ValueError(
            "mode_commands must be a TOML table"
        )

    output = {}

    for name, commands in modes.items():
        if not re.fullmatch(
            r"[a-z0-9_-]+", name
        ):
            raise ValueError(
                f"Invalid modulation name: {name!r}"
            )

        if name == "auto":
            raise ValueError(
                "auto is reserved for automatic negotiation"
            )

        output[name] = validate_commands(commands)

        if not output[name]:
            raise ValueError(
                f"Empty mode profile: {name}"
            )

    return output


def load_profile(name, directory=None):
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]+", name
    ):
        raise ValueError(
            f"Invalid hardware profile name: {name!r}"
        )

    directory = (
        Path(directory)
        if directory is not None
        else PROFILE_DIR
    )

    path = directory / f"{name}.toml"

    if not path.is_file():
        raise ValueError(
            f"Unknown hardware profile: {name}"
        )

    with path.open("rb") as stream:
        profile = tomllib.load(stream)

    unknown = set(profile) - ALLOWED_KEYS

    if unknown:
        raise ValueError(
            "Unsupported profile fields: "
            + ", ".join(sorted(unknown))
        )

    description = profile.get("description", name)

    if not isinstance(description, str):
        raise ValueError(
            "Profile description must be a string"
        )

    requires_rtscts = profile.get(
        "requires_rtscts", False
    )

    if not isinstance(requires_rtscts, bool):
        raise ValueError(
            "requires_rtscts must be boolean"
        )

    return {
        "description": description,
        "requires_rtscts": requires_rtscts,
        "reset_commands": validate_commands(
            profile.get("reset_commands", [])
        ),
        "init_commands": validate_commands(
            profile.get("init_commands", [])
        ),
        "mode_commands": validate_modes(
            profile.get("mode_commands", {})
        ),
        "diagnostic_commands": validate_diagnostic_commands(
            profile.get("diagnostic_commands", [])
        ),
    }


def resolve_modem(modem, directory=None):
    """
    Resolve a hardware profile and local overrides.

    Local reset_commands replace the factory baseline.
    Local init_commands replace the default initialization,
    independently of the factory baseline.
    Local mode_commands override individual modulation entries.
    Connection settings always remain in the local configuration.
    """

    if not isinstance(modem, dict):
        raise ValueError(
            "Modem configuration must be a table"
        )

    name = modem.get("profile", "generic")

    profile = load_profile(name, directory)

    result = dict(modem)

    result["profile"] = name

    online = modem.get("online_diagnostics", False)

    if not isinstance(online, bool):
        raise ValueError(
            "online_diagnostics must be boolean"
        )

    if online and name != "agere":
        raise ValueError(
            "Online diagnostics require the Agere profile"
        )

    result["online_diagnostics"] = online
    result["profile_description"] = (
        profile["description"]
    )

    rtscts = modem.get("rtscts", True)

    if not isinstance(rtscts, bool):
        raise ValueError(
            "rtscts must be boolean"
        )

    if profile["requires_rtscts"] and not rtscts:
        raise ValueError(
            f"Profile {name} requires RTS/CTS"
        )

    result["rtscts"] = rtscts

    result["reset_commands"] = validate_commands(
        modem.get(
            "reset_commands",
            profile["reset_commands"],
        )
    )

    result["init_commands"] = validate_commands(
        modem.get(
            "init_commands",
            profile["init_commands"],
        )
    )

    modes = dict(profile["mode_commands"])

    modes.update(
        validate_modes(
            modem.get("mode_commands", {})
        )
    )

    result["mode_commands"] = modes

    result["diagnostic_commands"] = (
        validate_diagnostic_commands(
            modem.get(
                "diagnostic_commands",
                profile["diagnostic_commands"],
            )
        )
    )

    return result
