import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


PROJECT_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = PROJECT_DIR / "config.json"
RECEIVER_KEY_ENV = "COMMS_RECEIVER_TOKEN"


@dataclass(frozen=True)
class ToolConfig:
    enabled: bool
    params: tuple[str, ...]


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}.")
        result[key] = value
    return result


def load_config(path: Path = CONFIG_PATH) -> Mapping[str, ToolConfig]:
    """Read and validate the tool allowlist once at startup."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
        if not isinstance(data, dict) or set(data) != {"tools"} or not isinstance(data["tools"], list):
            raise ValueError('Expected an object with a "tools" array.')

        config = {}
        for entry in data["tools"]:
            if not isinstance(entry, dict) or len(entry) != 1:
                raise ValueError("Each tool entry must contain exactly one tool name.")
            name, settings = next(iter(entry.items()))
            if not name or name in config:
                raise ValueError(f"Empty or duplicate tool name: {name!r}.")
            if not isinstance(settings, dict) or set(settings) != {"enabled", "params"}:
                raise ValueError(f"{name}: expected enabled and params fields.")
            enabled, params = settings["enabled"], settings["params"]
            if type(enabled) is not bool:
                raise ValueError(f"{name}: enabled must be true or false.")
            if (not isinstance(params, list) or any(not isinstance(param, str) or not param.isidentifier() for param in params)
                    or len(params) != len(set(params))):
                raise ValueError(f"{name}: params must be an array of unique parameter names.")
            config[name] = ToolConfig(enabled, tuple(params))
        return MappingProxyType(config)
    except (OSError, ValueError) as error:
        raise ValueError(f"Could not load {path}: {error}") from error
