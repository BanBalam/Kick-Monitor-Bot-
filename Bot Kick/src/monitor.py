"""
src/monitor.py
==============
Stream detection logic for Kick Stream Monitor.

Responsibilities:
    - Poll the Kick API to detect when a channel goes live or offline
    - Notify via callbacks (on_live, on_offline, on_error)
    - Handle network errors, retries and backoff transparently
    - Support a mock mode for local testing without a real stream

Uses curl_cffi to mimic Chrome's TLS fingerprint and bypass Cloudflare's
bot protection (which would otherwise return 403 on plain requests).
"""

import time
import threading
from typing import Any, Callable, Optional

from src.logger import log
from src.utils import check_internet, format_duration

# ── API endpoints ─────────────────────────────────────────────────────────────
_API_V1 = "https://kick.com/api/v1/channels/{channel}"
_API_V2 = "https://kick.com/api/v2/channels/{channel}"

# ── Retry configuration ───────────────────────────────────────────────────────
_MAX_RETRIES      = 5
_BASE_RETRY_DELAY = 10    # seconds
_MAX_RETRY_DELAY  = 300   # 5 minutes cap


class StreamMonitor:
    """
    Monitors a Kick.com channel and fires callbacks on state changes.

    Callbacks run in the monitor thread — call thread-safe methods when
    updating a GUI from these callbacks (e.g. use queue.Queue).

    Args:
        config:     Application configuration dict.
        on_live:    Called with stream_info dict when channel goes live.
        on_offline: Called when the stream ends.
        on_error:   Called with the exception when an error occurs.
    """

    def __init__(
        self,
        config: dict[str, Any],
        on_live:    Optional[Callable[[dict], None]] = None,
        on_offline: Optional[Callable[[], None]]     = None,
        on_error:   Optional[Callable[[Exception], None]] = None,
    ):
        self._config     = config
        self._channel    = config.get("channel", "")
        self._interval   = config.get("check_interval_seconds", 60)
        self._on_live    = on_live    or (lambda info: None)
        self._on_offline = on_offline or (lambda: None)
        self._on_error   = on_error   or (lambda e: None)

        self._running      = False
        self._was_live     = False
        self.stream_opened = False   # Tracks whether the browser was already opened

        # curl_cffi session (Chrome TLS fingerprint)
        self._session = self._make_session()

    # ── Session factory ───────────────────────────────────────────────────────

    @staticmethod
    def _make_session():
        """Creates a curl_cffi session impersonating Chrome to bypass Cloudflare."""
        try:
            from curl_cffi.requests import Session
            return Session(impersonate="chrome110")
        except ImportError:
            log.warning(
                "curl_cffi not installed. Falling back to requests — "
                "you may encounter 403 errors from Cloudflare."
            )
            import requests
            return requests.Session()

    # ── API calls ─────────────────────────────────────────────────────────────

    def fetch_channel_status(self) -> Optional[dict[str, Any]]:
        """
        Fetches channel data from the Kick API.

        Tries v1 first (richer data), falls back to v2 on 404.

        Returns:
            Parsed JSON dict on success, None on failure.
        """
        for endpoint in (_API_V1, _API_V2):
            url = endpoint.format(channel=self._channel)
            try:
                resp = self._session.get(url, timeout=15)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 404:
                    log.warning(f"Channel '{self._channel}' not found ({url}).")
                    return None
                log.debug(f"API returned {resp.status_code} for {url} — trying next endpoint.")
            except Exception as e:
                log.debug(f"Request error for {url}: {e}")
        return None

    @staticmethod
    def _extract_stream_info(data: dict) -> dict[str, Any]:
        """Extracts relevant stream information from raw API response."""
        livestream = data.get("livestream") or {}
        return {
            "channel":    data.get("slug", ""),
            "title":      livestream.get("session_title", ""),
            "viewers":    livestream.get("viewer_count", 0),
            "started_at": livestream.get("created_at", ""),
            "category":   (livestream.get("categories") or [{}])[0].get("name", ""),
            "thumbnail":  livestream.get("thumbnail", {}).get("url", ""),
        }

    def is_live(self, data: dict) -> bool:
        """Returns True if the API response indicates the channel is streaming."""
        return bool(data.get("livestream"))

    # ── Single check ──────────────────────────────────────────────────────────

    def check_once(self, mock_live: Optional[bool] = None) -> None:
        """
        Performs one status check and fires the appropriate callback.

        Args:
            mock_live: If True/False, simulate live/offline without API call.
                       If None, use the real Kick API.
        """
        if mock_live is not None:
            currently_live = mock_live
            stream_info = {
                "channel": self._channel, "title": "[TEST MODE]",
                "viewers": 0, "started_at": "", "category": "", "thumbnail": "",
            }
        else:
            if not check_internet():
                log.warning("No internet connection — skipping check.")
                return

            data = self.fetch_channel_status()
            if data is None:
                return

            currently_live = self.is_live(data)
            stream_info    = self._extract_stream_info(data) if currently_live else {}

        if currently_live and not self._was_live:
            log.info(
                f"🟢 '{self._channel}' is LIVE! "
                f"Viewers: {stream_info.get('viewers', 0):,} | "
                f"Title: {stream_info.get('title', 'N/A')}"
            )
            self._was_live = True
            self.stream_opened = False
            self._on_live(stream_info)

        elif not currently_live and self._was_live:
            log.info(f"🔴 '{self._channel}' went offline.")
            self._was_live = False
            self._on_offline()

        elif currently_live:
            viewers = stream_info.get("viewers", 0)
            log.debug(f"[{self._channel}] Still live — {viewers:,} viewers.")

        else:
            log.debug(f"[{self._channel}] Still offline.")

    # ── Main loop ─────────────────────────────────────────────────────────────

    def run(self, mock_live: Optional[bool] = None) -> None:
        """
        Starts the monitoring loop (blocking).

        Checks the channel status on each iteration with exponential
        backoff on consecutive failures.

        Args:
            mock_live: Passed through to check_once for test mode.
        """
        self._running = True
        consecutive_failures = 0
        retry_delay = _BASE_RETRY_DELAY

        log.info(
            f"🚀 Monitor started | Channel: '{self._channel}' | "
            f"Interval: {self._interval}s"
        )

        while self._running:
            try:
                self.check_once(mock_live=mock_live)
                consecutive_failures = 0
                retry_delay = _BASE_RETRY_DELAY

            except Exception as exc:
                consecutive_failures += 1
                self._on_error(exc)

                if consecutive_failures >= _MAX_RETRIES:
                    log.error(
                        f"Monitor: {consecutive_failures} consecutive failures. "
                        f"Waiting {format_duration(retry_delay)} before next attempt."
                    )
                    retry_delay = min(retry_delay * 2, _MAX_RETRY_DELAY)

            # Sleep in small increments so stop() responds quickly
            elapsed = 0.0
            sleep_unit = 0.5
            while self._running and elapsed < self._interval:
                time.sleep(sleep_unit)
                elapsed += sleep_unit

        log.info("Monitor stopped.")

    def stop(self) -> None:
        """Signals the monitoring loop to stop after the current iteration."""
        self._running = False
        log.info("Monitor: stop signal sent.")
