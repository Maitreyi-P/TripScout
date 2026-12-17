import json
import os
from datetime import datetime
from pathlib import Path

CACHE_DIR = Path(__file__).parent / "cache"
MODES = ("live", "cached")


def get_mode() -> str:
    return (os.environ.get("TRIPSCOUT_MODE") or "live").strip().lower()


def _path(kind: str, key: str) -> Path:
    return CACHE_DIR / f"{kind}_{key}.json"


def save(kind: str, key: str, args: dict, result: dict) -> None:
    CACHE_DIR.mkdir(exist_ok=True)
    data = {"saved_at": datetime.now().isoformat(timespec="seconds"), "args": args, "result": result}
    _path(kind, key).write_text(json.dumps(data, indent=2))


def load(kind: str, key: str) -> dict | None:
    path = _path(kind, key)
    if not path.exists():
        return None
    return json.loads(path.read_text())["result"]


def miss_error(what: str) -> dict:
    return {
        "error": f"Cache miss: no cached result for {what}. "
        "Set TRIPSCOUT_MODE=live to fetch and cache it."
    }
