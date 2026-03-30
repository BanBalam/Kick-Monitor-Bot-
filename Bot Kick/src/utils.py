"""
src/utils.py
============
Shared utilities for Kick Stream Monitor.

Responsibilities:
    - Load and validate JSON configuration
    - Persist config to user's AppData directory
    - Internet connectivity check
    - Exponential backoff retry decorator
    - Miscellaneous helpers
"""

import os
import json
import time
import socket
import functools
from pathlib import Path
from typing import Any, Callable, Optional

from src.logger import log

# ── Config location ───────────────────────────────────────────────────────────
# Config is stored in the OS user data directory — never in the project folder.
# This keeps credentials out of the working directory and off the Desktop.
APP_NAME     = "KickStreamMonitor"
APP_DATA_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
CONFIG_FILE  = APP_DATA_DIR / "config.json"

# ── Default configuration ─────────────────────────────────────────────────────
# All values are generic placeholders — no credentials or personal data.
DEFAULT_CONFIG: dict[str, Any] = {
    "channel":                "",          # YOUR_CHANNEL_NAME
    "check_interval_seconds": 60,          # DEFAULT_CHECK_INTERVAL
    "open_browser":           True,
    "browser":                "default",   # "default" | "brave" | "chrome" | "firefox"
    "stream_url":             "https://kick.com/{channel}",
    "chat": {
        "enabled":               False,
        "token":                 "",       # YOUR_KICK_TOKEN_HERE
        "messages_file":         "messages.json",
        "emote_interval_seconds": 30,
        "comment_interval_min":  45,
        "comment_interval_max":  60,
    },
    "notifications": {
        "title":         "Stream is Live!",
        "body_template": "{channel} is now live on Kick!",
        "duration":      10,
    },
    "retry": {
        "max_retries": 5,
        "base_delay":  10,
        "max_delay":   300,
    },
}


# ── Internal helpers ──────────────────────────────────────────────────────────

def _ensure_config() -> Path:
    """
    Ensures config.json exists in AppData.
    Creates it with generic defaults if missing (first run).
    """
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
        log.info(f"Default config created at {CONFIG_FILE}")
    return CONFIG_FILE


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merges two dicts. Override values take precedence."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


# ── Public API ────────────────────────────────────────────────────────────────

def load_config(path: Optional[Path] = None) -> dict[str, Any]:
    """
    Loads config from AppData/KickStreamMonitor/config.json.
    Creates the file with defaults on first run.

    Args:
        path: Override path (for CLI --config flag). Defaults to AppData.

    Returns:
        Merged configuration dict (defaults + user values).

    Raises:
        SystemExit: If the JSON file is malformed.
    """
    if path is None:
        path = _ensure_config()
    try:
        with open(path, encoding="utf-8") as f:
            user_config = json.load(f)
        config = deep_merge(DEFAULT_CONFIG, user_config)
        log.info(f"Config loaded from {path}")
        return config
    except json.JSONDecodeError as e:
        log.critical(f"Malformed config.json — {e}")
        raise SystemExit(1)


def save_config(config: dict[str, Any], path: Optional[Path] = None) -> None:
    """Persists configuration to JSON file in AppData."""
    if path is None:
        path = CONFIG_FILE
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    log.info(f"Config saved to {path}")


def get_stream_url(config: dict[str, Any]) -> str:
    """Builds the stream URL by substituting {channel} placeholder."""
    return config["stream_url"].replace("{channel}", config["channel"])


def check_internet(host: str = "8.8.8.8", port: int = 53, timeout: float = 5.0) -> bool:
    """
    Checks internet connectivity by attempting a TCP connection to a DNS server.

    Returns:
        True if connection succeeds, False otherwise.
    """
    try:
        socket.setdefaulttimeout(timeout)
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect((host, port))
        return True
    except OSError:
        return False


def format_duration(seconds: float) -> str:
    """Converts seconds to a human-readable string (e.g. '2h 15m 30s')."""
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)


def retry_with_backoff(
    max_retries: int = 5,
    base_delay: float = 10.0,
    max_delay: float = 300.0,
    exceptions: tuple = (Exception,),
):
    """
    Decorator: retries a function with exponential backoff on failure.

    Args:
        max_retries: Maximum number of retry attempts.
        base_delay:  Initial delay between retries (seconds).
        max_delay:   Maximum delay cap (seconds).
        exceptions:  Exception types that trigger a retry.

    Example:
        @retry_with_backoff(max_retries=3, base_delay=5)
        def fetch_data():
            ...
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = base_delay
            for attempt in range(1, max_retries + 2):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    if attempt > max_retries:
                        log.error(f"[{func.__name__}] Failed after {max_retries} retries: {e}")
                        raise
                    log.warning(
                        f"[{func.__name__}] Attempt {attempt}/{max_retries} failed: {e}. "
                        f"Retrying in {delay:.0f}s..."
                    )
                    time.sleep(delay)
                    delay = min(delay * 2, max_delay)
        return wrapper
    return decorator
