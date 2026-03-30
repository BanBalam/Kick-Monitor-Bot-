# ⚡ Kick Stream Monitor

> Automated stream watcher, desktop notifier and human-like chat bot for [Kick.com](https://kick.com) — built for Windows in Python.

![Python](https://img.shields.io/badge/Python-3.11+-3776ab?style=flat-square&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078d4?style=flat-square&logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)
![Status](https://img.shields.io/badge/Status-Active-22c55e?style=flat-square)

---

## Description

**Kick Stream Monitor** is a desktop utility that watches a Kick.com channel in the background and reacts automatically when the stream goes live. It sends a Windows toast notification, opens the stream in your preferred browser, and optionally participates in chat using a configurable chat bot that adapts its tone to the current mood of the audience.

All credentials and personal configuration stay **local on your machine** — never in the repository.

---

## What it does

- 🔍 **Polls the Kick API** at a configurable interval to detect live/offline state changes
- 🔔 **Sends native Windows notifications** when a stream starts or ends
- 🌐 **Opens the stream automatically** in your preferred browser (Brave, Chrome, Firefox, or system default)
- 💬 **Participates in chat** with human-like timing — sends emotes and short comments based on the current vibe of the chat
- 📁 **Logs all activity** to a rotating log file in the `logs/` directory
- 🖥️ **GUI and CLI modes** — a dark-mode Tkinter interface or headless terminal operation

---

## Features

| Feature | Details |
|---------|---------|
| Stream detection | Uses `curl_cffi` to mimic Chrome TLS fingerprint — bypasses Cloudflare bot protection |
| Desktop notifications | `win10toast` with `plyer` fallback |
| Browser selection | Configurable: `"default"`, `"brave"`, `"chrome"`, `"firefox"` |
| Chat bot — emotes | Sent every ~30 seconds, context-aware per chat vibe |
| Chat bot — comments | Each comment used **only once per stream** — no repeated messages |
| Vibe detection | Reads recent chat via Pusher WebSocket and selects the matching message pool |
| Message pool exhaustion | Falls back to emotes automatically when all comments have been used |
| Configurable messages | All emotes and comments live in `messages.json` — fully customizable, gitignored |
| Config storage | Config stored in system `AppData` — not in the project folder |
| Retry and backoff | Network failures handled with exponential backoff |
| Structured logging | Rotating log file (5 MB × 3 backups) + colored console output |

---

## Requirements

- **OS:** Windows 10 or Windows 11
- **Python:** 3.11 or higher
- **pip:** included with Python

### Python dependencies

| Package | Purpose |
|---------|---------|
| `curl-cffi` | TLS fingerprint spoofing (Chrome) — bypasses Cloudflare |
| `requests` | Standard HTTP requests |
| `websocket-client` | Real-time chat reading via Pusher WebSocket |
| `win10toast` | Windows desktop notifications |
| `plyer` | Notification fallback |
| `pywin32` | Windows API integration |

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/kick-stream-monitor.git
cd kick-stream-monitor
```

### 2. Create a virtual environment

```bash
python -m venv venv
venv\Scripts\activate
```

> On PowerShell, if you get an execution policy error:
> ```powershell
> Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
> ```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

---

## Configuration

### Step 1 — Create your `config.json`

The app stores its configuration in your system's user data directory:

```
%APPDATA%\KickStreamMonitor\config.json
```

On **first run**, the app creates this file automatically with generic defaults. You can also create it manually:

```bash
# From the project root
copy config.example.json "%APPDATA%\KickStreamMonitor\config.json"
```

Then open the file and set your values:

```json
{
  "channel": "your_channel_slug",
  "check_interval_seconds": 60,
  "open_browser": true,
  "browser": "default",
  "chat": {
    "enabled": false,
    "token": "YOUR_KICK_TOKEN_HERE"
  }
}
```

### Config field reference

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `channel` | string | `""` | Kick channel slug (the part after `kick.com/`) |
| `check_interval_seconds` | int | `60` | How often to poll for live status |
| `open_browser` | bool | `true` | Open the stream on browser automatically |
| `browser` | string | `"default"` | `"default"` · `"brave"` · `"chrome"` · `"firefox"` |
| `stream_url` | string | `"https://kick.com/{channel}"` | URL template — `{channel}` is replaced at runtime |
| `chat.enabled` | bool | `false` | Enable the chat bot |
| `chat.token` | string | `""` | Your Kick Bearer token (see below) |
| `chat.messages_file` | string | `"messages.json"` | Path to your custom messages file |
| `chat.emote_interval_seconds` | int | `30` | Seconds between emote messages |
| `chat.comment_interval_min` | int | `45` | Minimum seconds between text comments |
| `chat.comment_interval_max` | int | `60` | Maximum seconds between text comments |
| `notifications.title` | string | `"Stream is Live!"` | Notification title |
| `notifications.body_template` | string | `"{channel} is now live on Kick!"` | Notification body (`{channel}`, `{title}`, `{viewers}` available) |
| `notifications.duration` | int | `10` | Notification display duration (seconds) |
| `retry.max_retries` | int | `5` | Maximum retry attempts on network error |
| `retry.base_delay` | int | `10` | Initial retry delay in seconds |
| `retry.max_delay` | int | `300` | Max retry delay cap in seconds |

---

### Step 2 — Get your Kick chat token

> ⚠️ The chat bot sends messages **as your Kick account**. Only use a token from an account you own. Do not share your token with anyone.

The token is a standard Bearer token issued by Kick when you are logged in. You can capture it from your own browser session:

1. Log in to [kick.com](https://kick.com) in your browser.
2. Open **Developer Tools** → `F12` → **Network** tab.
3. Send any message in a chat.
4. Find the request to `/api/v2/messages/send/...` in the network log.
5. In the **Request Headers**, locate the `Authorization` header.
6. Copy the value after `Bearer ` (do not copy the word "Bearer").

The token looks like: `123456789|AbCdEfGhIjKlMnOpQrStUvWxYz`

6. Paste it into your `config.json`:
```json
{
  "chat": {
    "enabled": true,
    "token": "123456789|AbCdEfGhIjKlMnOpQrStUvWxYz"
  }
}
```

> **Token expiration:** Kick tokens expire when you log out or after a period of inactivity. If the bot stops sending messages, repeat this process to get a fresh token.

---

### Step 3 — Customize your chat messages (optional)

Create your personal `messages.json` from the included template:

```bash
copy messages.example.json messages.json
```

Edit `messages.json` with your own comments and emotes. The file is gitignored — only you will ever see its contents.

**File structure:**

```json
{
  "emotes": {
    "funny":   ["[emote:37226:KEKW]"],
    "hype":    ["[emote:4148074:HYPERCLAP]"],
    "chill":   ["[emote:4148128:mericCat]"],
    "neutral": ["[emote:37226:KEKW]", "[emote:4148074:HYPERCLAP]"]
  },
  "comments": {
    "funny":  ["lmao", "no way"],
    "hype":   ["let's go!!", "goat"],
    "chill":  ["good stream", "solid content"],
    "random": ["how's chat?", "great stream today"]
  },
  "vibe_keywords": {
    "funny": ["lol", "lmao", "haha", "kekw"],
    "hype":  ["goat", "insane", "lets go", "wow"],
    "chill": ["nice", "good", "solid"]
  }
}
```

**How to find Kick emote IDs:**
1. Type an emote name in any Kick chat to trigger the autocomplete.
2. Open DevTools → right-click the emote image → **Inspect**.
3. Find the image URL: `https://files.kick.com/emotes/37226/fullsize` → ID is `37226`.
4. Format: `[emote:ID:EmoteName]` — example: `[emote:37226:KEKW]`

---

## Running the project

### GUI mode (recommended)

```bash
python main_gui.py
```

A dark-mode window will open with:
- Channel status indicator (live / offline / checking)
- Real-time event log
- Configuration panel (editable at runtime)
- Start / Stop controls

### CLI mode

```bash
# Monitor from config
python main.py

# Simulate stream live (no real stream needed for testing)
python main.py --test

# Override channel at runtime
python main.py --channel CHANNEL_NAME

# Override check interval
python main.py --interval 30

# Notify only — skip opening the browser
python main.py --no-browser

# Use a custom config file
python main.py --config /path/to/config.json

# All options
python main.py --help
```

---

## Building a standalone `.exe`

You can package the app as a single executable for distribution or personal use:

```bash
pip install pyinstaller

pyinstaller --onefile --noconsole --name "KickMonitor" ^
    --add-data "src;src" ^
    --collect-all curl_cffi ^
    main_gui.py
```

The executable is generated at `dist/KickMonitor.exe`.

> Config and messages are read from `AppData` at runtime — the `.exe` does not need any files alongside it.

### Auto-start with Windows

To launch the monitor automatically at login, create a shortcut to `KickMonitor.exe` in the Windows Startup folder:

```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
```

---

## Repository structure

```
kick-stream-monitor/
│
├── src/
│   ├── __init__.py          # Package marker
│   ├── logger.py            # Colored console + rotating file logger
│   ├── utils.py             # Config I/O, retry decorator, helpers
│   ├── monitor.py           # Kick API polling, stream state detection
│   ├── notifier.py          # Windows notifications + browser launcher
│   └── chat_bot.py          # Human-like chat bot (SOLID architecture)
│
├── logs/
│   └── .gitkeep             # Versioned placeholder — actual logs are gitignored
│
├── main.py                  # CLI entry point
├── main_gui.py              # GUI entry point (Tkinter)
├── requirements.txt         # Python dependencies
│
├── config.example.json      # ✅ Config template — safe to commit (no secrets)
├── messages.example.json    # ✅ Message template — safe to commit
├── .env.example             # ✅ Environment template — safe to commit
├── .gitignore               # Excludes secrets, venv, build artifacts, logs
└── README.md
```

---

## Troubleshooting

### Getting `403 Forbidden` from the Kick API

Kick uses Cloudflare bot detection. The app uses `curl_cffi` to bypass it by impersonating Chrome's TLS handshake.

```bash
pip install curl-cffi
```

If you still get 403 errors, Cloudflare may have updated its fingerprint requirements. Check for a newer version:

```bash
pip install --upgrade curl-cffi
```

---

### Chat bot is not sending messages

**Symptom:** Messages appear in the log but don't show in chat.

Possible causes:

| Cause | Fix |
|-------|-----|
| Token expired | Repeat the token capture process from browser DevTools |
| Wrong token format | Token should be `NUMBERS|LETTERS` — do not include `"Bearer "` |
| Account banned or timed out | Check your Kick account status |
| Message rejected (422) | Message may contain restricted content |

Check `logs/monitor.log` for specific `401`, `403` or `422` error codes.

---

### Desktop notifications not appearing

```bash
pip install win10toast pywin32
```

If notifications still do not appear, check Windows Focus Assist / Do Not Disturb settings — these can suppress notifications from third-party apps.

---

### `websocket-client` not found

```bash
pip install websocket-client
```

The chat reader will be disabled if this package is missing. The bot can still send messages but will not adapt to chat context.

---

### Application opens in the wrong browser

Change the `"browser"` field in your `config.json`:

```json
{ "browser": "brave" }
```

Supported values: `"default"` · `"brave"` · `"chrome"` · `"firefox"`

---

## Security and privacy

### What stays local

The following files are **gitignored** and never leave your machine:

| File | Why it's private |
|------|-----------------|
| `config.json` | Contains your token, channel name and personal preferences |
| `messages.json` | Contains your personal chat messages |
| `.env` | May contain environment credentials |
| `logs/*.log` | Contains runtime activity data |
| `venv/` | Local Python environment |
| `dist/`, `build/` | Compiled executables |

### What is version-controlled

Only generic, non-sensitive files are committed:

- Source code (`src/`, `main.py`, `main_gui.py`)
- Dependency list (`requirements.txt`)
- Example templates (`*.example.*`, `.env.example`)
- Documentation (`README.md`, `.gitignore`)

### Token security

- Your Kick Bearer token authenticates as **you** — treat it like a password.
- Do not paste it in any public channel, issue, or pull request.
- If you believe your token was exposed: **log out of Kick** to invalidate it, then log back in and capture a new one.
- The token is stored only in `config.json` on your local machine.

---

## Files that must not be committed

```
config.json          ← contains your token and channel
messages.json        ← your personal chat messages
.env                 ← environment credentials
logs/*.log           ← runtime activity
venv/                ← local Python environment
dist/, build/        ← compiled artifacts
*.spec               ← PyInstaller build config with local paths
_test_*.py           ← internal development scripts
```

These are all covered by `.gitignore` — they will never be staged by Git accidentally.

---

## Potential future improvements

- [ ] Support for multiple channels monitored simultaneously
- [ ] Webhook notifications (Discord, Telegram)
- [ ] Token refresh flow via browser automation
- [ ] Cross-platform support (Linux/macOS with alternative notification backend)
- [ ] Web UI instead of Tkinter
- [ ] Message scheduling — send specific messages at specific stream times
- [ ] Stream analytics dashboard (viewers over time, peak viewers)

---

## License

This project is licensed under the **MIT License**.

```
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## Contributing

Contributions, issues and feature requests are welcome.

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Commit your changes: `git commit -m 'Add my feature'`
4. Push to the branch: `git push origin feature/my-feature`
5. Open a Pull Request

---

<p align="center">Made with Python 🐍 for the Kick.com community</p>
