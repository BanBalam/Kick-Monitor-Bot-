"""
src/chat_bot.py
===============
Human-like chat bot for Kick.com streams.

Architecture (SOLID):
    MessageLoader  — loads messages from messages.json (I/O only)
    MessageStore   — holds typed message pools for each vibe
    MessagePool    — tracks used comments per session (no repeats)
    VibeMatcher    — pure functions: analyzes chat context → vibe string
    ChatReader     — reads live chat via Pusher WebSocket
    KickChatBot    — orchestrator: uses all of the above

All emotes and comments are loaded from messages.json (gitignored).
No messages are hardcoded in source. See messages.example.json for the format.

Schedule:
    - Every ~emote_interval_seconds (default 30s ± jitter): sends an emote
    - Every 45–60s (alternating): sends a comment (each used only once per stream)
    - When all comments are exhausted → falls back to emotes until stream ends
"""

import json
import re
import random
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional

import requests

from src.logger import log


# ═══════════════════════════════════════════════════════════════════════════════
# DATA LAYER
# ═══════════════════════════════════════════════════════════════════════════════

class MessageStore:
    """
    Immutable container for loaded message pools and vibe patterns.

    Populated by MessageLoader from messages.json.
    All fields have sensible fallback defaults so the bot works even
    if the user hasn't created a messages.json yet.
    """

    _DEFAULT_EMOTE   = "Pog"
    _DEFAULT_COMMENT = "good stream"

    def __init__(self, data: dict):
        emotes   = data.get("emotes",   {})
        comments = data.get("comments", {})
        keywords = data.get("vibe_keywords", {})

        self.emotes: dict[str, list[str]] = {
            "funny":   emotes.get("funny",   [self._DEFAULT_EMOTE]),
            "hype":    emotes.get("hype",    [self._DEFAULT_EMOTE]),
            "chill":   emotes.get("chill",   [self._DEFAULT_EMOTE]),
            "neutral": emotes.get("neutral", [self._DEFAULT_EMOTE]),
        }
        self.comments: dict[str, list[str]] = {
            "funny":  comments.get("funny",  [self._DEFAULT_COMMENT]),
            "hype":   comments.get("hype",   [self._DEFAULT_COMMENT]),
            "chill":  comments.get("chill",  [self._DEFAULT_COMMENT]),
            "random": comments.get("random", [self._DEFAULT_COMMENT]),
        }

        # Compile vibe detection patterns from config keywords
        _kw_defaults = {
            "funny": ["lol", "lmao", "haha"],
            "hype":  ["goat", "lets go", "wow"],
            "chill": ["nice", "good", "solid"],
        }
        self.vibe_patterns: dict[str, re.Pattern] = {}
        for vibe, defaults in _kw_defaults.items():
            words = keywords.get(vibe, defaults)
            if words:
                pattern = "|".join(re.escape(w) for w in words)
                self.vibe_patterns[vibe] = re.compile(pattern, re.I)

    def all_comments(self) -> list[str]:
        """Returns a flat list of all comments across all vibes."""
        result: list[str] = []
        for pool in self.comments.values():
            result.extend(pool)
        return result


class MessagePool:
    """
    Tracks which comments have been sent during the current stream session.

    Guarantees each comment is used at most once per stream.
    When all comments are exhausted, pick_comment() returns None
    and the caller should fall back to an emote.
    Resets automatically when the stream ends (via reset()).
    """

    def __init__(self, store: MessageStore):
        self._store = store
        self._used:  set[str] = set()

    def pick_comment(self, vibe: str, last_sent: str) -> Optional[str]:
        """
        Returns an unused comment for the given vibe, or None if exhausted.

        Tries the vibe-specific pool first, then any remaining comment.

        Args:
            vibe:      Current chat vibe ("funny", "hype", "chill", "random").
            last_sent: Last sent message (avoids immediate repetition).

        Returns:
            A comment string, or None if the session pool is exhausted.
        """
        pool = self._store.comments.get(vibe, self._store.comments["random"])
        available = [c for c in pool if c not in self._used and c != last_sent]

        # Fall through to any comment not used yet
        if not available:
            all_comments = self._store.all_comments()
            available = [c for c in all_comments if c not in self._used and c != last_sent]

        if not available:
            log.debug("MessagePool: all comments used this stream — falling back to emote.")
            return None

        chosen = random.choice(available)
        self._used.add(chosen)
        return chosen

    def reset(self) -> None:
        """Clears the used-set when the stream ends."""
        count = len(self._used)
        self._used.clear()
        log.info(f"MessagePool reset — {count} unique comments used this stream.")

    @property
    def exhausted(self) -> bool:
        return len(self._used) >= len(self._store.all_comments())


# ═══════════════════════════════════════════════════════════════════════════════
# I/O LAYER
# ═══════════════════════════════════════════════════════════════════════════════

class MessageLoader:
    """
    Loads messages.json from disk. Single responsibility: file I/O only.

    Returns a MessageStore with fallback defaults if the file is absent
    or malformed, so the bot degrades gracefully.
    """

    def __init__(self, path: Path):
        self._path = path

    def load(self) -> MessageStore:
        """
        Parses messages.json and returns a MessageStore.

        Returns:
            MessageStore with user data, or defaults on any error.
        """
        if not self._path.exists():
            log.warning(
                f"messages.json not found at '{self._path}'. "
                "Copy messages.example.json → messages.json and customize it. "
                "Running with minimal default messages."
            )
            return MessageStore({})

        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            log.info(f"Messages loaded from '{self._path}'.")
            return MessageStore(data)
        except json.JSONDecodeError as e:
            log.error(f"Invalid JSON in messages file: {e} — using defaults.")
            return MessageStore({})


# ═══════════════════════════════════════════════════════════════════════════════
# DOMAIN LAYER
# ═══════════════════════════════════════════════════════════════════════════════

class VibeMatcher:
    """
    Analyzes recent chat messages and returns the current 'vibe'.

    Pure static methods — no state, fully testable in isolation.

    Vibes:
        "funny"  — chat is laughing
        "hype"   — chat is excited/hype
        "chill"  — calm, relaxed chat
        "random" — no clear pattern
    """

    @staticmethod
    def analyze(messages: list[str], patterns: dict[str, re.Pattern]) -> str:
        """
        Determines the dominant vibe from recent chat messages.

        Args:
            messages: Recent chat messages (most recent first).
            patterns: Compiled regex patterns per vibe from MessageStore.

        Returns:
            Vibe string: "funny", "hype", "chill", or "random".
        """
        if not messages or not patterns:
            return "random"

        sample = " ".join(messages[:15]).lower()
        scores = {vibe: len(pat.findall(sample)) for vibe, pat in patterns.items()}

        top_vibe  = max(scores, key=lambda v: scores[v])
        top_score = scores[top_vibe]

        return top_vibe if top_score >= 2 else "random"


class ChatReader:
    """
    Reads Kick.com chat in real-time via Pusher WebSocket.

    Maintains a rolling deque of recent messages for vibe analysis.
    Automatically reconnects on disconnection.
    """

    _PUSHER_KEY     = "32cbd69e4b950bf97679"
    _PUSHER_CLUSTER = "us2"

    def __init__(self, chatroom_id: int, history_size: int = 30):
        self._chatroom_id = chatroom_id
        self._recent:  deque[str] = deque(maxlen=history_size)
        self._ws       = None
        self._running  = False
        self._thread:  Optional[threading.Thread] = None

    def _ws_url(self) -> str:
        return (
            f"wss://ws-{self._PUSHER_CLUSTER}.pusher.com/app/{self._PUSHER_KEY}"
            f"?protocol=7&client=kick-stream-monitor&version=1.0&flash=false"
        )

    def _on_message(self, ws, raw: str) -> None:
        try:
            msg   = json.loads(raw)
            event = msg.get("event", "")

            if event == "pusher:connection_established":
                ws.send(json.dumps({
                    "event": "pusher:subscribe",
                    "data":  {"auth": "", "channel": f"chatrooms.{self._chatroom_id}.v2"},
                }))
                log.debug(f"ChatReader: subscribed to chatrooms.{self._chatroom_id}.v2")

            elif event in ("App\\Events\\ChatMessageSent", "App\\Events\\MessageSent"):
                data    = json.loads(msg.get("data", "{}"))
                content = data.get("content", "").strip()
                if content:
                    self._recent.append(content)

        except Exception as e:
            log.debug(f"ChatReader message parse error: {e}")

    def start(self) -> None:
        """Starts the WebSocket reader in a daemon thread."""
        try:
            import websocket

            def _run() -> None:
                while self._running:
                    try:
                        self._ws = websocket.WebSocketApp(
                            self._ws_url(),
                            on_message=self._on_message,
                            on_error=lambda ws, e: log.debug(f"ChatReader WS error: {e}"),
                            on_close=lambda ws, *a: log.debug("ChatReader WS closed."),
                        )
                        self._ws.run_forever(ping_interval=30, ping_timeout=10)
                    except Exception as e:
                        log.debug(f"ChatReader: reconnecting in 10s ({e})")
                    if self._running:
                        time.sleep(10)

            self._running = True
            self._thread  = threading.Thread(target=_run, daemon=True, name="ChatReader-WS")
            self._thread.start()
            log.info("ChatReader started — reading live chat via WebSocket.")

        except ImportError:
            log.warning("websocket-client not installed. ChatReader disabled.")

    def stop(self) -> None:
        self._running = False
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    def get_recent(self) -> list[str]:
        """Returns recent messages, most recent first."""
        return list(reversed(self._recent))


# ═══════════════════════════════════════════════════════════════════════════════
# APPLICATION LAYER
# ═══════════════════════════════════════════════════════════════════════════════

class KickChatBot:
    """
    Human-like chat bot for Kick.com.

    Sends messages via the Kick REST API using Bearer token authentication.
    Reads live chat context via WebSocket Pusher to adapt to the current vibe.

    All chat messages and emotes are loaded from messages.json (gitignored).
    No messages are hardcoded in this class.

    Schedule:
        Thread A — Emote loop:   fires every ~emote_interval_seconds (default 30s ± jitter)
        Thread B — Comment loop: fires every 45–60s alternating, each comment used once per stream
    """

    def __init__(self, config: dict[str, Any]):
        chat_cfg = config.get("chat", {})

        self._channel  = config.get("channel", "")
        self._enabled  = chat_cfg.get("enabled", False)
        self._token    = chat_cfg.get("token", "")

        self._running:     bool = False
        self._connected:   bool = False
        self._channel_id:  Optional[int] = None
        self._chatroom_id: Optional[int] = None
        self._reader:      Optional[ChatReader] = None
        self._last_sent:   str = ""

        # Message configuration
        self._emote_interval = chat_cfg.get("emote_interval_seconds", 30)
        self._comment_min    = chat_cfg.get("comment_interval_min",    45)
        self._comment_max    = chat_cfg.get("comment_interval_max",    60)
        self._jitter         = 8

        # Load messages from file
        messages_path = Path(chat_cfg.get("messages_file", "messages.json"))
        store         = MessageLoader(messages_path).load()
        self._store   = store
        self._pool    = MessagePool(store)

        # HTTP session
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent":    (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            "Accept":        "application/json",
            "Authorization": f"Bearer {self._token}",
            "Content-Type":  "application/json",
            "Referer":       f"https://kick.com/{self._channel}",
            "Origin":        "https://kick.com",
        })

    # ── Validation ────────────────────────────────────────────────────────────

    def _validate(self) -> bool:
        if not self._enabled:
            return False
        if not self._token:
            log.warning("Chat bot: no token configured — set chat.token in config.json.")
            return False
        if not self._channel:
            log.error("Chat bot: no channel configured.")
            return False
        return True

    # ── Channel ID resolution ─────────────────────────────────────────────────

    def _fetch_channel_ids(self) -> bool:
        """Resolves channel_id and chatroom_id from the Kick API."""
        try:
            from curl_cffi.requests import Session as CffiSession
            s    = CffiSession(impersonate="chrome110")
            resp = s.get(f"https://kick.com/api/v1/channels/{self._channel}", timeout=10)
            if resp.status_code == 200:
                data              = resp.json()
                self._channel_id  = data.get("id")
                chatroom          = data.get("chatroom", {}) or {}
                self._chatroom_id = chatroom.get("id")
                log.debug(f"Chat bot: channel_id={self._channel_id}, chatroom_id={self._chatroom_id}")
                return bool(self._channel_id and self._chatroom_id)
        except Exception as e:
            log.warning(f"Chat bot: failed to fetch channel IDs: {e}")
        return False

    # ── Sending ───────────────────────────────────────────────────────────────

    def send_message(self, text: str) -> bool:
        """
        Sends a message to Kick chat via the REST API.

        Args:
            text: Message content (plain text or emote format string).

        Returns:
            True on success, False on any error.
        """
        if not self._chatroom_id:
            return False
        try:
            url  = f"https://kick.com/api/v2/messages/send/{self._chatroom_id}"
            resp = self._session.post(url, json={"content": text, "type": "message"}, timeout=10)

            if resp.status_code in (200, 201):
                log.info(f"[Chat → {self._channel}] '{text}'")
                self._last_sent = text
                self._connected = True
                return True
            elif resp.status_code == 401:
                log.error("Chat bot: invalid token (401) — update chat.token in config.json.")
                self._running = False
            elif resp.status_code == 403:
                log.warning("Chat bot: 403 — possibly banned or rate-limited.")
            elif resp.status_code == 422:
                log.warning(f"Chat bot: message rejected (422): {resp.text[:120]}")
            else:
                log.warning(f"Chat bot: unexpected {resp.status_code}: {resp.text[:120]}")
        except Exception as e:
            log.error(f"Chat bot: error sending message: {e}")
        return False

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _pick_emote(self, vibe: str) -> str:
        pool    = self._store.emotes.get(vibe, self._store.emotes["neutral"])
        choices = [e for e in pool if e != self._last_sent]
        return random.choice(choices if choices else pool)

    def _get_vibe(self) -> str:
        recent = self._reader.get_recent() if self._reader else []
        return VibeMatcher.analyze(recent, self._store.vibe_patterns)

    def _sleep_interruptible(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.5)

    # ── Loops ─────────────────────────────────────────────────────────────────

    def _emote_loop(self) -> None:
        """Thread A: sends a contextual emote every ~emote_interval_seconds."""
        log.info(f"Chat bot [Emote]: started — every ~{self._emote_interval}s")
        time.sleep(10)   # Small startup delay

        while self._running:
            vibe  = self._get_vibe()
            emote = self._pick_emote(vibe)
            self.send_message(emote)

            wait = self._emote_interval + random.uniform(-self._jitter, self._jitter)
            log.debug(f"Chat bot [Emote]: next in {wait:.0f}s (vibe={vibe})")
            self._sleep_interruptible(wait)

    def _comment_loop(self) -> None:
        """
        Thread B: sends a comment every 45–60s (alternating).
        Each comment sent at most once per stream session.
        Falls back to an emote when all comments are exhausted.
        """
        log.info("Chat bot [Comment]: started — alternating min/max interval")
        time.sleep(25)   # Offset from emote loop
        use_min = random.choice([True, False])

        while self._running:
            vibe    = self._get_vibe()
            comment = self._pool.pick_comment(vibe, self._last_sent)

            if comment is not None:
                self.send_message(comment)
            else:
                self.send_message(self._pick_emote(vibe))

            base = self._comment_min if use_min else self._comment_max
            wait = base + random.uniform(-5, 5)
            log.debug(
                f"Chat bot [Comment]: next in {wait:.0f}s "
                f"(vibe={vibe}, used={len(self._pool._used)}/{len(self._store.all_comments())})"
            )
            use_min = not use_min
            self._sleep_interruptible(wait)

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> bool:
        """
        Connects to the Kick API, starts the chat reader and sending loops.

        Returns:
            True if started successfully, False otherwise.
        """
        if not self._validate():
            return False

        if not self._fetch_channel_ids():
            log.error("Chat bot: could not resolve channel IDs — bot disabled.")
            return False

        if self._chatroom_id:
            self._reader = ChatReader(self._chatroom_id)
            self._reader.start()
            time.sleep(3)   # Allow WebSocket to connect before first message

        self._running = True

        threading.Thread(
            target=self._emote_loop, daemon=True, name="ChatBot-Emote"
        ).start()
        threading.Thread(
            target=self._comment_loop, daemon=True, name="ChatBot-Comment"
        ).start()

        log.info(f"Chat bot started for #{self._channel}")
        return True

    def stop(self) -> None:
        """Stops the bot and resets the comment pool for the next stream."""
        self._running = False
        if self._reader:
            self._reader.stop()
        self._pool.reset()
        self._connected = False
        log.info("Chat bot stopped.")

    @property
    def is_connected(self) -> bool:
        return self._connected
