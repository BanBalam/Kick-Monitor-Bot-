"""
main_gui.py
===========
Tkinter GUI entry point for Kick Stream Monitor.

Features:
    - Start/Stop monitoring with a single button click
    - Real-time channel status (Live / Offline / Checking)
    - Live event log with auto-scroll
    - Editable configuration panel (channel, interval, options)
    - Dark mode UI with Kick.com green accent color
    - Animated live indicator
    - Threaded monitor (GUI never blocks)

Usage:
    python main_gui.py
"""

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import threading
import queue
import time
from pathlib import Path
from typing import Optional, Any

from src.logger import log, LOG_FILE
from src.utils import load_config, save_config, get_stream_url
from src.monitor import StreamMonitor
from src.notifier import notify_stream_live, notify_stream_offline
from src.chat_bot import KickChatBot

# ── Color palette (dark mode + Kick green) ────────────────────────────────────
COLORS = {
    "bg":          "#0f0f0f",
    "surface":     "#1a1a1a",
    "surface2":    "#242424",
    "border":      "#2d2d2d",
    "kick_green":  "#53fc18",
    "kick_dark":   "#3ab811",
    "text":        "#ffffff",
    "text_muted":  "#888888",
    "error":       "#ff4444",
    "warning":     "#ffaa00",
    "online":      "#53fc18",
    "offline":     "#666666",
    "log_bg":      "#0d0d0d",
    "log_text":    "#b8ffb0",
}

FONTS = {
    "title":    ("Segoe UI", 18, "bold"),
    "subtitle": ("Segoe UI", 11),
    "body":     ("Segoe UI", 10),
    "small":    ("Segoe UI", 9),
    "mono":     ("Consolas", 9),
    "status":   ("Segoe UI", 13, "bold"),
    "counter":  ("Segoe UI", 24, "bold"),
}


# ── Log bridge ────────────────────────────────────────────────────────────────

class LogHandler:
    """Routes logger output to the GUI via a thread-safe queue."""

    def __init__(self, q: queue.Queue):
        import logging
        self._queue   = q
        self._handler = logging.StreamHandler()
        self._handler.emit = self._emit

    def _emit(self, record) -> None:
        import logging
        fmt = logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S")
        self._queue.put(("log", fmt.format(record)))

    def attach(self) -> None:
        import logging
        logging.getLogger("kick_monitor").addHandler(self._handler)

    def detach(self) -> None:
        import logging
        logging.getLogger("kick_monitor").removeHandler(self._handler)


# ── Main window ───────────────────────────────────────────────────────────────

class KickMonitorGUI:
    """Main application window for Kick Stream Monitor."""

    def __init__(self, root: tk.Tk):
        self.root   = root
        self.config: dict[str, Any] = load_config()

        # State
        self._monitor:        Optional[StreamMonitor] = None
        self._chat_bot:       Optional[KickChatBot]   = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._stream_opened   = False
        self._is_monitoring   = False
        self._is_live         = False
        self._queue:  queue.Queue = queue.Queue()
        self._blink   = False

        self._setup_window()
        self._build_ui()
        self._load_config_to_ui()

        self._log_handler = LogHandler(self._queue)
        self._log_handler.attach()

        self._process_queue()
        self._update_indicator()

        log.info("GUI ready. Set your channel and press ▶ Start.")

    # ── Window setup ──────────────────────────────────────────────────────────

    def _setup_window(self) -> None:
        self.root.title("⚡ Kick Stream Monitor")
        self.root.geometry("860x680")
        self.root.minsize(700, 560)
        self.root.configure(bg=COLORS["bg"])
        self.root.resizable(True, True)

        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth()  - 860) // 2
        y = (self.root.winfo_screenheight() - 680) // 2
        self.root.geometry(f"+{x}+{y}")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        self._build_header()
        self._build_status_panel()
        self._build_config_panel()
        self._build_log_panel()
        self._build_footer()

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=COLORS["bg"], pady=16)
        header.pack(fill=tk.X, padx=20)

        title_frame = tk.Frame(header, bg=COLORS["bg"])
        title_frame.pack(side=tk.LEFT)

        tk.Label(title_frame, text="⚡ Kick Stream Monitor",
                 font=FONTS["title"], bg=COLORS["bg"], fg=COLORS["kick_green"]).pack(anchor=tk.W)
        tk.Label(title_frame, text="Automated stream monitoring for Kick.com",
                 font=FONTS["small"], bg=COLORS["bg"], fg=COLORS["text_muted"]).pack(anchor=tk.W)

        btn_frame = tk.Frame(header, bg=COLORS["bg"])
        btn_frame.pack(side=tk.RIGHT)

        self._btn_start = tk.Button(
            btn_frame, text="▶  Start", font=("Segoe UI", 10, "bold"),
            bg=COLORS["kick_green"], fg="#000000",
            activebackground=COLORS["kick_dark"], activeforeground="#000000",
            relief=tk.FLAT, padx=18, pady=8, cursor="hand2",
            command=self._start_monitoring,
        )
        self._btn_start.pack(side=tk.LEFT, padx=(0, 8))

        self._btn_stop = tk.Button(
            btn_frame, text="⏹  Stop", font=("Segoe UI", 10, "bold"),
            bg=COLORS["surface2"], fg=COLORS["text_muted"],
            activebackground=COLORS["border"], activeforeground=COLORS["text"],
            relief=tk.FLAT, padx=18, pady=8, cursor="hand2",
            state=tk.DISABLED, command=self._stop_monitoring,
        )
        self._btn_stop.pack(side=tk.LEFT)

    def _build_status_panel(self) -> None:
        frame = tk.LabelFrame(
            self.root, text="  Channel Status  ",
            font=FONTS["small"], bg=COLORS["surface"], fg=COLORS["text_muted"],
            bd=1, relief=tk.SOLID, padx=16, pady=12,
        )
        frame.pack(fill=tk.X, padx=20, pady=(0, 8))

        left = tk.Frame(frame, bg=COLORS["surface"])
        left.pack(side=tk.LEFT)

        self._live_indicator = tk.Label(
            left, text="●", font=("Segoe UI", 28),
            bg=COLORS["surface"], fg=COLORS["offline"],
        )
        self._live_indicator.pack(side=tk.LEFT, padx=(0, 12))

        info = tk.Frame(frame, bg=COLORS["surface"])
        info.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._status_label = tk.Label(
            info, text="STOPPED", font=FONTS["status"],
            bg=COLORS["surface"], fg=COLORS["text_muted"],
        )
        self._status_label.pack(anchor=tk.W)

        self._detail_label = tk.Label(
            info, text="Configure your channel and press Start.",
            font=FONTS["small"], bg=COLORS["surface"], fg=COLORS["text_muted"],
        )
        self._detail_label.pack(anchor=tk.W)

        self._viewers_label = tk.Label(
            frame, text="", font=("Segoe UI", 22, "bold"),
            bg=COLORS["surface"], fg=COLORS["kick_green"],
        )
        self._viewers_label.pack(side=tk.RIGHT, padx=12)

    def _build_config_panel(self) -> None:
        frame = tk.LabelFrame(
            self.root, text="  Configuration  ",
            font=FONTS["small"], bg=COLORS["surface"], fg=COLORS["text_muted"],
            bd=1, relief=tk.SOLID, padx=16, pady=10,
        )
        frame.pack(fill=tk.X, padx=20, pady=(0, 8))

        row1 = tk.Frame(frame, bg=COLORS["surface"])
        row1.pack(fill=tk.X, pady=(0, 6))

        tk.Label(row1, text="Channel:", font=FONTS["body"],
                 bg=COLORS["surface"], fg=COLORS["text_muted"]).pack(side=tk.LEFT)
        self._channel_var = tk.StringVar()
        tk.Entry(row1, textvariable=self._channel_var, font=FONTS["body"],
                 bg=COLORS["surface2"], fg=COLORS["text"],
                 insertbackground=COLORS["kick_green"],
                 relief=tk.FLAT, bd=4, width=20).pack(side=tk.LEFT, padx=(6, 24))

        tk.Label(row1, text="Interval (sec):", font=FONTS["body"],
                 bg=COLORS["surface"], fg=COLORS["text_muted"]).pack(side=tk.LEFT)
        self._interval_var = tk.StringVar()
        tk.Entry(row1, textvariable=self._interval_var, font=FONTS["body"],
                 bg=COLORS["surface2"], fg=COLORS["text"],
                 insertbackground=COLORS["kick_green"],
                 relief=tk.FLAT, bd=4, width=8).pack(side=tk.LEFT, padx=(6, 0))

        row2 = tk.Frame(frame, bg=COLORS["surface"])
        row2.pack(fill=tk.X)

        self._open_browser_var = tk.BooleanVar()
        tk.Checkbutton(row2, text="Open browser automatically",
                       variable=self._open_browser_var, font=FONTS["body"],
                       bg=COLORS["surface"], fg=COLORS["text"],
                       selectcolor=COLORS["surface2"],
                       activebackground=COLORS["surface"],
                       activeforeground=COLORS["text"]).pack(side=tk.LEFT, padx=(0, 24))

        self._chat_enabled_var = tk.BooleanVar()
        tk.Checkbutton(row2, text="Enable chat bot",
                       variable=self._chat_enabled_var, font=FONTS["body"],
                       bg=COLORS["surface"], fg=COLORS["text"],
                       selectcolor=COLORS["surface2"],
                       activebackground=COLORS["surface"],
                       activeforeground=COLORS["text"]).pack(side=tk.LEFT)

        tk.Button(row2, text="💾 Save Config", font=FONTS["small"],
                  bg=COLORS["surface2"], fg=COLORS["text"],
                  activebackground=COLORS["border"],
                  relief=tk.FLAT, padx=12, pady=4, cursor="hand2",
                  command=self._save_config_from_ui).pack(side=tk.RIGHT)

    def _build_log_panel(self) -> None:
        frame = tk.LabelFrame(
            self.root, text="  Live Events  ",
            font=FONTS["small"], bg=COLORS["surface"], fg=COLORS["text_muted"],
            bd=1, relief=tk.SOLID,
        )
        frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 8))

        self._log_text = scrolledtext.ScrolledText(
            frame, font=FONTS["mono"], bg=COLORS["log_bg"], fg=COLORS["log_text"],
            insertbackground=COLORS["kick_green"], relief=tk.FLAT,
            wrap=tk.WORD, state=tk.DISABLED, padx=10, pady=8,
        )
        self._log_text.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
        self._log_text.tag_configure("warning", foreground=COLORS["warning"])
        self._log_text.tag_configure("error",   foreground=COLORS["error"])
        self._log_text.tag_configure("live",    foreground=COLORS["kick_green"])
        self._log_text.tag_configure("offline", foreground=COLORS["offline"])

        bottom = tk.Frame(frame, bg=COLORS["surface"], pady=4)
        bottom.pack(fill=tk.X, padx=8)

        tk.Button(bottom, text="🗑 Clear log", font=FONTS["small"],
                  bg=COLORS["surface2"], fg=COLORS["text_muted"],
                  relief=tk.FLAT, padx=8, pady=2, cursor="hand2",
                  command=self._clear_log).pack(side=tk.LEFT)

        tk.Button(bottom, text="📁 Open log file", font=FONTS["small"],
                  bg=COLORS["surface2"], fg=COLORS["text_muted"],
                  relief=tk.FLAT, padx=8, pady=2, cursor="hand2",
                  command=self._open_log_file).pack(side=tk.LEFT, padx=(8, 0))

    def _build_footer(self) -> None:
        footer = tk.Frame(self.root, bg=COLORS["bg"], pady=6)
        footer.pack(fill=tk.X, padx=20)

        self._footer_label = tk.Label(
            footer,
            text="Kick Stream Monitor — Python 3.11+ | Press Ctrl+C to exit",
            font=FONTS["small"], bg=COLORS["bg"], fg=COLORS["text_muted"],
        )
        self._footer_label.pack(side=tk.LEFT)

    # ── Control logic ─────────────────────────────────────────────────────────

    def _start_monitoring(self) -> None:
        if self._is_monitoring:
            return

        self._save_config_from_ui(silent=True)
        channel = self.config.get("channel", "")

        if not channel.strip():
            messagebox.showerror("Error", "Channel name cannot be empty.")
            return

        self._monitor = StreamMonitor(
            config=self.config,
            on_live=self._on_live,
            on_offline=self._on_offline,
            on_error=self._on_error,
        )
        self._is_monitoring = True
        self._stream_opened = False

        self._monitor_thread = threading.Thread(
            target=self._monitor.run, daemon=True, name="Monitor-Thread"
        )
        self._monitor_thread.start()

        self._btn_start.config(state=tk.DISABLED)
        self._btn_stop.config(state=tk.NORMAL, fg=COLORS["text"])
        self._status_label.config(text="MONITORING", fg=COLORS["warning"])
        self._detail_label.config(text=f"Checking '{channel}'...")
        self._footer_label.config(text=f"Monitoring active — channel: {channel}")
        self._log_gui(f"✅ Monitoring started for channel: {channel}", tag="info")

    def _stop_monitoring(self) -> None:
        if not self._is_monitoring:
            return

        if self._monitor:
            self._monitor.stop()
        if self._chat_bot:
            self._chat_bot.stop()
            self._chat_bot = None

        self._is_monitoring = False
        self._is_live = False
        self._stream_opened = False

        self._btn_start.config(state=tk.NORMAL)
        self._btn_stop.config(state=tk.DISABLED, fg=COLORS["text_muted"])
        self._live_indicator.config(fg=COLORS["offline"])
        self._status_label.config(text="STOPPED", fg=COLORS["text_muted"])
        self._detail_label.config(text="Monitoring stopped.")
        self._viewers_label.config(text="")
        self._log_gui("⏹ Monitoring stopped.", tag="offline")

    # ── Callbacks ─────────────────────────────────────────────────────────────

    def _on_live(self, stream_info: dict[str, Any]) -> None:
        self._is_live = True
        self._queue.put(("live", stream_info))

    def _on_offline(self) -> None:
        self._is_live = False
        self._queue.put(("offline", None))

    def _on_error(self, exc: Exception) -> None:
        self._queue.put(("error", str(exc)))

    # ── Queue processor ───────────────────────────────────────────────────────

    def _process_queue(self) -> None:
        try:
            while True:
                event_type, data = self._queue.get_nowait()

                if event_type == "live":
                    self._handle_live(data)
                elif event_type == "offline":
                    self._handle_offline()
                elif event_type == "error":
                    self._log_gui(f"⚠ Error: {data}", tag="error")
                    self._status_label.config(text="ERROR", fg=COLORS["error"])
                elif event_type == "log":
                    self._log_gui(data)

        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._process_queue)

    def _handle_live(self, stream_info: dict[str, Any]) -> None:
        channel = stream_info.get("channel", "")
        title   = stream_info.get("title", "No title")
        viewers = stream_info.get("viewers", 0)

        self._status_label.config(text="🔴 LIVE", fg=COLORS["kick_green"])
        self._detail_label.config(text=f"🎮 {title}", fg=COLORS["text"])
        self._viewers_label.config(text=f"👥 {viewers:,}")
        self._live_indicator.config(fg=COLORS["kick_green"])
        self._log_gui(
            f"🟢 {channel} is LIVE! Title: '{title}' | Viewers: {viewers:,}", tag="live"
        )

        browser_opened = notify_stream_live(
            stream_info=stream_info,
            config=self.config,
            already_opened=self._stream_opened,
        )
        if browser_opened:
            self._stream_opened = True

        if self.config.get("chat", {}).get("enabled", False):
            if self._chat_bot is None:
                self._chat_bot = KickChatBot(self.config)
            if not self._chat_bot.is_connected:
                self._chat_bot.start()

    def _handle_offline(self) -> None:
        channel = self.config.get("channel", "channel")
        self._status_label.config(text="OFFLINE", fg=COLORS["offline"])
        self._detail_label.config(text=f"'{channel}' is not live.")
        self._viewers_label.config(text="")
        self._live_indicator.config(fg=COLORS["offline"])
        self._stream_opened = False
        self._log_gui(f"🔴 '{channel}' went offline.", tag="offline")

        notify_stream_offline(channel=channel, config=self.config)
        if self._chat_bot:
            self._chat_bot.stop()
            self._chat_bot = None

    # ── Animated indicator ────────────────────────────────────────────────────

    def _update_indicator(self) -> None:
        if self._is_live:
            self._blink = not self._blink
            color = COLORS["kick_green"] if self._blink else COLORS["kick_dark"]
            self._live_indicator.config(fg=color)
        self.root.after(800, self._update_indicator)

    # ── Config management ─────────────────────────────────────────────────────

    def _load_config_to_ui(self) -> None:
        self._channel_var.set(self.config.get("channel", ""))
        self._interval_var.set(str(self.config.get("check_interval_seconds", 60)))
        self._open_browser_var.set(self.config.get("open_browser", True))
        self._chat_enabled_var.set(self.config.get("chat", {}).get("enabled", False))

    def _save_config_from_ui(self, silent: bool = False) -> None:
        channel = self._channel_var.get().strip()
        if not channel:
            if not silent:
                messagebox.showwarning("Warning", "Channel field cannot be empty.")
            return

        try:
            interval = int(self._interval_var.get())
            if interval < 10:
                raise ValueError("Minimum 10 seconds")
        except ValueError as e:
            if not silent:
                messagebox.showerror("Error", f"Invalid interval: {e}")
            return

        self.config["channel"]                = channel
        self.config["check_interval_seconds"] = interval
        self.config["open_browser"]           = self._open_browser_var.get()
        self.config.setdefault("chat", {})["enabled"] = self._chat_enabled_var.get()

        save_config(self.config)
        if not silent:
            self._log_gui("💾 Configuration saved.", tag="info")

    # ── Log utilities ─────────────────────────────────────────────────────────

    def _log_gui(self, message: str, tag: str = "info") -> None:
        self._log_text.config(state=tk.NORMAL)
        self._log_text.insert(tk.END, message + "\n", tag)
        self._log_text.see(tk.END)
        self._log_text.config(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self._log_text.config(state=tk.NORMAL)
        self._log_text.delete(1.0, tk.END)
        self._log_text.config(state=tk.DISABLED)

    def _open_log_file(self) -> None:
        import os
        if LOG_FILE.exists():
            os.startfile(str(LOG_FILE))
        else:
            messagebox.showinfo("Info", "Log file doesn't exist yet.")

    # ── Clean shutdown ────────────────────────────────────────────────────────

    def _on_close(self) -> None:
        if self._is_monitoring:
            if messagebox.askyesno(
                "Confirm exit",
                "Monitoring is active. Stop it and exit?",
            ):
                self._stop_monitoring()
            else:
                return
        self._log_handler.detach()
        self.root.quit()
        self.root.destroy()


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("clam")
    except Exception:
        pass
    KickMonitorGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
