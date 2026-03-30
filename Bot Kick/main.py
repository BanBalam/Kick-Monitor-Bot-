"""
main.py
=======
CLI entry point for Kick Stream Monitor.

Usage:
    python main.py                       # Normal monitoring (uses config.json)
    python main.py --test                # Simulate channel live (no real stream needed)
    python main.py --test-offline        # Simulate channel offline
    python main.py --channel YOUR_CHAN   # Override channel from config
    python main.py --interval 30         # Override check interval
    python main.py --no-browser          # Notify only, don't open browser
    python main.py --config /path/to/cfg # Use a custom config file
"""

import sys
import argparse
import signal
from pathlib import Path
from typing import Optional, Any

from src.logger import log
from src.utils import load_config
from src.monitor import StreamMonitor
from src.notifier import notify_stream_live, notify_stream_offline
from src.chat_bot import KickChatBot


# ── Global state ──────────────────────────────────────────────────────────────

_monitor:  Optional[StreamMonitor] = None
_chat_bot: Optional[KickChatBot]   = None
config:    dict[str, Any]          = {}


# ── Monitor callbacks ─────────────────────────────────────────────────────────

def on_stream_live(stream_info: dict[str, Any]) -> None:
    """Fired when the channel goes live."""
    global _chat_bot

    browser_opened = notify_stream_live(
        stream_info=stream_info,
        config=config,
        already_opened=_monitor.stream_opened if _monitor else False,
    )

    if browser_opened and _monitor:
        _monitor.stream_opened = True

    if config.get("chat", {}).get("enabled", False):
        if _chat_bot is None:
            _chat_bot = KickChatBot(config)
        if not _chat_bot.is_connected:
            _chat_bot.start()


def on_stream_offline() -> None:
    """Fired when the stream ends."""
    global _chat_bot

    notify_stream_offline(
        channel=config.get("channel", "channel"),
        config=config,
    )

    if _chat_bot and _chat_bot.is_connected:
        _chat_bot.stop()
        _chat_bot = None


def on_monitor_error(exc: Exception) -> None:
    """Fired on monitor errors (logged, not fatal)."""
    log.warning(f"Monitor error: {exc}")


# ── Clean shutdown ────────────────────────────────────────────────────────────

def handle_shutdown(signum, frame) -> None:
    """Handles Ctrl+C and SIGTERM cleanly."""
    log.info("\n⏹ Shutdown signal received. Stopping...")
    if _monitor:
        _monitor.stop()
    if _chat_bot:
        _chat_bot.stop()
    sys.exit(0)


# ── Argument parsing ──────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="kick-monitor",
        description="Kick.com stream monitor for Windows",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                        # Monitor channel from config.json
  python main.py --test                 # Simulate stream live (quick test)
  python main.py --channel YOUR_CHANNEL # Monitor a specific channel
  python main.py --interval 30          # Check every 30 seconds
  python main.py --no-browser           # Notify only, skip browser
        """,
    )

    parser.add_argument("--test",        action="store_true",
                        help="Test mode: simulate channel live")
    parser.add_argument("--test-offline", action="store_true",
                        help="Test mode: simulate channel offline")
    parser.add_argument("--channel",     type=str, default=None,
                        help="Override channel name from config")
    parser.add_argument("--interval",    type=int, default=None,
                        help="Override check interval (seconds)")
    parser.add_argument("--no-browser",  action="store_true",
                        help="Don't open browser on live detection")
    parser.add_argument("--config",      type=str, default=None,
                        help="Path to a custom config file")

    return parser.parse_args()


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    global config, _monitor, _chat_bot

    args = parse_args()

    # Load configuration
    config_path = Path(args.config) if args.config else None
    config = load_config(config_path)

    # Apply CLI overrides
    if args.channel:
        config["channel"] = args.channel
        log.info(f"Channel overridden to: '{args.channel}'")

    if args.interval:
        config["check_interval_seconds"] = args.interval
        log.info(f"Interval overridden to: {args.interval}s")

    if args.no_browser:
        config["open_browser"] = False
        log.info("Browser auto-open disabled.")

    # Register shutdown handlers
    signal.signal(signal.SIGINT,  handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    # Create monitor
    _monitor = StreamMonitor(
        config=config,
        on_live=on_stream_live,
        on_offline=on_stream_offline,
        on_error=on_monitor_error,
    )

    # Determine run mode
    if args.test:
        log.info("=" * 60)
        log.info("  TEST MODE — Simulating LIVE stream")
        log.info("  Press Ctrl+C to stop.")
        log.info("=" * 60)
        mock_mode: Optional[bool] = True

    elif args.test_offline:
        log.info("=" * 60)
        log.info("  TEST MODE — Simulating OFFLINE channel")
        log.info("=" * 60)
        mock_mode = False

    else:
        mock_mode = None   # Use real Kick API

    # Start monitoring
    log.info(f"🚀 Kick Stream Monitor | Channel: {config['channel']}")
    try:
        _monitor.run(mock_live=mock_mode)
    except KeyboardInterrupt:
        handle_shutdown(None, None)


if __name__ == "__main__":
    main()
