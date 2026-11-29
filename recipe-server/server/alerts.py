"""The server's problems to Alex's Telegram (the bot and chat the to-do
notifier uses, TELEGRAM_* in the Pi's .env). Rate limit as the notifier does:
one message when a job starts failing, the next only after it has worked again."""
import os
import re
import threading

import requests

_failing: set[str] = set()
_lock = threading.Lock()


def ok(job: str) -> None:
    with _lock:
        _failing.discard(job)


def failed(job: str, error: object) -> None:
    with _lock:
        if job in _failing:
            return
        _failing.add(job)
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        text = f"⚠️ שרת ספר המתכונים: {job}\n{type(error).__name__ if isinstance(error, Exception) else ''} {error}"
        threading.Thread(target=_send, args=(token, chat, text[:3500]), daemon=True).start()


def _send(token: str, chat: str, text: str) -> None:
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text}, timeout=20)
    except requests.RequestException:
        pass  # an alert must never break the thing it reports on


def route(method: str, path: str) -> str:
    """One job per route, not per recipe: ids (a segment with a digit, but not v1) become …"""
    return f"{method} {re.sub(r'/(?!v[0-9]+(?:/|$))[^/]*[0-9][^/]*', '/…', path)}"
