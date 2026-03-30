"""
src/notifier.py
===============
Handles desktop notifications and browser launching for Kick Stream Monitor.

Responsibilities:
    - Send Windows desktop notifications (win10toast with plyer fallback)
    - Open the stream in the configured browser (configurable, not hardcoded)
    - Prevent duplicate browser tabs for the same stream session

Browser configuration (config.json → "browser"):
    "default"  — Use the system default browser
    "brave"    — Look for Brave Browser in standard install paths
    "chrome"   — Look for Google Chrome in standard install paths
    "firefox"  — Look for Mozilla Firefox in standard install paths
"""

import subprocess
import webbrowser
from pathlib import Path
from typing import Any, Optional

from src.logger import log
from src.utils import get_stream_url

# ── Standard install paths per browser ───────────────────────────────────────
# These are standard Windows installation directories — not personal paths.
_BROWSER_PATHS: dict[str, list[str]] = {
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
        str(Path.home() / "AppData" / "Local" / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"),
    ],
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe"),
    ],
    "firefox": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ],
}


# ── Browser helpers ───────────────────────────────────────────────────────────

def _find_browser_exe(browser_pref: str) -> Optional[str]:
    """
    Finds the executable for the requested browser.

    Args:
        browser_pref: Browser name from config ("brave", "chrome", "firefox").

    Returns:
        Absolute path to the executable, or None if not found.
    """
    candidates = _BROWSER_PATHS.get(browser_pref.lower(), [])
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def open_browser(url: str, config: dict[str, Any]) -> None:
    """
    Opens a URL in the configured browser.

    Falls back to the system default browser if the configured one is not found.

    Args:
        url:    URL to open.
        config: Application configuration dict.
    """
    browser_pref = config.get("browser", "default").lower()

    if browser_pref != "default":
        exe_path = _find_browser_exe(browser_pref)
        if exe_path:
            try:
                subprocess.Popen([exe_path, url])
                log.info(f"Opened in {browser_pref}: {url}")
                return
            except Exception as e:
                log.warning(
                    f"Failed to open {browser_pref} ({exe_path}): {e} — "
                    "falling back to system default."
                )
        else:
            log.warning(
                f"Browser '{browser_pref}' not found at any standard path. "
                "Falling back to system default."
            )

    webbrowser.open(url)
    log.info(f"Opened in system default browser: {url}")


# ── Notification helpers ──────────────────────────────────────────────────────

def _send_notification(title: str, message: str, duration: int) -> None:
    """
    Sends a Windows desktop notification.

    Tries win10toast first, falls back to plyer.notification.

    Args:
        title:    Notification title.
        message:  Notification body text.
        duration: How long the notification is displayed (seconds).
    """
    try:
        from win10toast import ToastNotifier
        ToastNotifier().show_toast(
            title, message,
            duration=duration,
            threaded=True,
        )
        return
    except Exception:
        pass

    try:
        from plyer import notification
        notification.notify(title=title, message=message, timeout=duration)
        return
    except Exception:
        pass

    log.info(f"[Notification] {title} — {message}")


# ── Public API ────────────────────────────────────────────────────────────────

def notify_stream_live(
    stream_info: dict[str, Any],
    config: dict[str, Any],
    already_opened: bool = False,
) -> bool:
    """
    Fires a 'stream is live' notification and optionally opens the browser.

    Args:
        stream_info:    Dict from StreamMonitor._extract_stream_info().
        config:         Application configuration.
        already_opened: If True, skip opening the browser (prevents duplicates).

    Returns:
        True if the browser was opened this call, False otherwise.
    """
    channel  = stream_info.get("channel", config.get("channel", ""))
    title    = stream_info.get("title", "")
    viewers  = stream_info.get("viewers", 0)
    notif_cfg = config.get("notifications", {})

    notif_title = notif_cfg.get("title", "Stream is Live!")
    body_tpl    = notif_cfg.get("body_template", "{channel} is now live on Kick!")
    duration    = notif_cfg.get("duration", 10)

    body = body_tpl.format(channel=channel, title=title, viewers=viewers)
    _send_notification(notif_title, body, duration)
    log.info(f"Notification sent: {notif_title} — {body}")

    browser_opened = False
    if config.get("open_browser", True) and not already_opened:
        url = get_stream_url(config)
        open_browser(url, config)
        browser_opened = True

    return browser_opened


def notify_stream_offline(channel: str, config: dict[str, Any]) -> None:
    """
    Fires a 'stream ended' notification.

    Args:
        channel: Channel name (for the notification message).
        config:  Application configuration.
    """
    notif_cfg = config.get("notifications", {})
    duration  = notif_cfg.get("duration", 10)

    _send_notification(
        title="Stream Ended",
        message=f"{channel} is no longer live.",
        duration=duration,
    )
    log.info(f"Stream offline notification sent for '{channel}'.")
