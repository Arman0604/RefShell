"""Load local user preferences without creating directories or files."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_config_path, user_data_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigError(Exception):
    """Safe diagnostic for an invalid local configuration."""


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    plain: bool = False
    open_limit: int = Field(default=20, ge=1, le=1000)
    editor: str = Field(default="code", min_length=1, max_length=4096)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    config_file: Path
    preferences: Preferences
    using_defaults: bool


def load_settings() -> Settings:
    override = os.getenv("REFSHELL_HOME")
    if override is None:
        data = user_data_path("refshell", appauthor=False)
        config = user_config_path("refshell", appauthor=False) / "config.toml"
    else:
        data = Path(override)
        if not data.is_absolute():
            raise ConfigError("Set REFSHELL_HOME to an absolute directory path.")
        config = data / "config.toml"

    try:
        with config.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ConfigError("Keep config.toml within 64 KiB.")
        prefs = Preferences.model_validate(tomllib.loads(raw.decode("utf-8")))
    except FileNotFoundError:
        return Settings(data, config, Preferences(), using_defaults=True)
    except (UnicodeError, tomllib.TOMLDecodeError, ValidationError):
        raise ConfigError(
            "Invalid config.toml. Check UTF-8 TOML, plain, editor and open_limit (1-1000)."
        ) from None
    except OSError:
        raise ConfigError("Cannot read config.toml. Check the directory and permissions.") from None
    return Settings(data, config, prefs, using_defaults=False)
