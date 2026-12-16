"""Phone notifications through Telegram and/or ntfy.

Settings are read from environment variables, or from a .env file next to this one:
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   - a Telegram bot you created with @BotFather
    NTFY_TOPIC                             - a topic name on ntfy.sh (install the ntfy app
                                             and subscribe to the same name)
Either, both or neither can be set; with neither, messages are only printed.

Usage:
    python notify.py --test            # send a test message to every configured channel
    python notify.py --telegram-chat   # show the chat id after you message your bot
"""
import argparse
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).with_name(".env")


def load_env(path: Path = ENV_FILE) -> None:
    """Read KEY=value lines into os.environ without overriding values already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def channels() -> list[str]:
    out = []
    if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        out.append("telegram")
    if os.environ.get("NTFY_TOPIC"):
        out.append("ntfy")
    return out


def _telegram(text: str) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=10).read()


def _ntfy(text: str, title: str) -> None:
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    req = urllib.request.Request(f"{server}/{os.environ['NTFY_TOPIC']}", data=text.encode("utf-8"),
                                 headers={"Title": title, "Priority": "high"})
    urllib.request.urlopen(req, timeout=10).read()


def send(text: str, title: str = "Nifty alert") -> list[str]:
    """Send to every configured channel. Returns the channels that worked; never raises."""
    sent = []
    for name, fn in (("telegram", lambda: _telegram(text)), ("ntfy", lambda: _ntfy(text, title))):
        if name not in channels():
            continue
        try:
            fn()
            sent.append(name)
        except Exception as e:  # a failed notification must not stop the alerts
            print(f"  ({name} notification failed: {e})", flush=True)
    return sent


def telegram_chat_ids() -> list[tuple[int, str]]:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=10) as resp:
        updates = json.load(resp).get("result", [])
    chats = {}
    for u in updates:
        chat = (u.get("message") or u.get("channel_post") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("username") or chat.get("title") or chat.get("first_name", "")
    return list(chats.items())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--telegram-chat", action="store_true")
    args = ap.parse_args()
    load_env()
    if args.telegram_chat:
        if not os.environ.get("TELEGRAM_BOT_TOKEN"):
            raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env first")
        ids = telegram_chat_ids()
        if not ids:
            raise SystemExit("No messages yet: send any message to your bot in Telegram, then run this again")
        for chat_id, name in ids:
            print(f"TELEGRAM_CHAT_ID={chat_id}   ({name})")
    elif args.test:
        if not channels():
            raise SystemExit("No channel configured: set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID or NTFY_TOPIC in .env")
        print("Sent via:", ", ".join(send("Test from your Nifty CPR alerts. Notifications are working.")) or "nothing")


if __name__ == "__main__":
    main()
