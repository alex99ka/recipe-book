"""Push notifications to the app (FCM), sent from here: the Firebase project is
on Spark, which has no Cloud Functions.

The app registers each device's FCM token (PUT /me/push); the per-type
switches live in app_users.notify (missing means on). The service account
needs "Firebase Cloud Messaging API Admin" on alex-todo-shopping.

Sending never blocks or fails the request that caused it: it runs on a thread,
and a push that can't go out is only logged.
"""
import json
import os
import threading

import accounts
import db

# What the app shows in Settings, by key. Keep in sync with lib/core/notifications.dart.
TYPES = ("inbox", "comments", "translated")

APP_URL = os.environ.get("APP_URL", "https://alex-recipe-book.web.app").rstrip("/")


def register(uid: str, token: str):
    """A device moves to whoever signed in on it last."""
    with db.get_conn() as conn:
        conn.execute("INSERT INTO push_tokens (token, uid) VALUES (%s, %s) "
                     "ON CONFLICT (token) DO UPDATE SET uid = excluded.uid, updated_at = now()",
                     (token, uid))


def forget(uid: str, token: str):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM push_tokens WHERE token = %s AND uid = %s", (token, uid))


def prefs(uid: str) -> dict[str, bool]:
    with db.get_conn() as conn:
        row = conn.execute("SELECT notify FROM app_users WHERE uid = %s", (uid,)).fetchone()
    saved = (row and row["notify"]) or {}
    return {t: bool(saved.get(t, True)) for t in TYPES}


def set_prefs(uid: str, changes: dict[str, bool]):
    with db.get_conn() as conn:
        conn.execute("UPDATE app_users SET notify = coalesce(notify, '{}'::jsonb) || %s::jsonb "
                     "WHERE uid = %s", (json.dumps(changes), uid))


def readers(book_key: str) -> set[str]:
    """Who reads a book: its owner, or the household's members as last seen
    (books.households keeps them; only people who used the app have tokens)."""
    if book_key.startswith("user:"):
        return {book_key[5:]}
    if book_key.startswith("shared:"):
        with db.get_conn() as conn:
            return {r["uid"] for r in conn.execute(
                "SELECT uid FROM book_members WHERE book_key = %s", (book_key,)).fetchall()}
    hid = book_key.split(":")[1]
    with db.get_conn() as conn:
        rows = conn.execute("SELECT uid FROM app_users WHERE households @> %s::jsonb",
                            (json.dumps([{"id": hid}]),)).fetchall()
    return {r["uid"] for r in rows}


def _tokens(uids: set[str], kind: str) -> list[str]:
    if not uids:
        return []
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT t.token FROM push_tokens t LEFT JOIN app_users u ON u.uid = t.uid "
            "WHERE t.uid = ANY(%s) AND coalesce((u.notify ->> %s)::boolean, true)",
            (list(uids), kind)).fetchall()
    return [r["token"] for r in rows]


def _fcm(tokens: list[str], title: str, body: str, data: dict) -> list[str]:
    """Sends; returns the tokens FCM says are gone."""
    from firebase_admin import messaging
    res = messaging.send_each_for_multicast(
        messaging.MulticastMessage(
            tokens=tokens,
            notification=messaging.Notification(title=title, body=body),
            data=data,
            android=messaging.AndroidConfig(priority="high"),
            # The web: a tap opens the app's site.
            webpush=messaging.WebpushConfig(fcm_options=messaging.WebpushFCMOptions(link=APP_URL)),
        ),
        app=accounts._firebase(),
    )
    return [t for t, r in zip(tokens, res.responses)
            if not r.success and isinstance(r.exception, messaging.UnregisteredError)]


def _deliver(uids: set[str], kind: str, title: str, body: str, data: dict):
    try:
        tokens = _tokens(uids, kind)
        if not tokens:
            return
        gone = _fcm(tokens, title, body[:200], {k: str(v) for k, v in data.items()})
        if gone:
            with db.get_conn() as conn:
                conn.execute("DELETE FROM push_tokens WHERE token = ANY(%s)", (gone,))
    except Exception as e:
        print(f"push {kind} failed: {e}", flush=True)


def notify(uids: set[str], kind: str, title: str, body: str, data: dict | None = None):
    """[kind] is one of TYPES; [data] tells the app what to open on a tap
    ({"recipe": id, "title": ...} or {"inbox": "1"})."""
    assert kind in TYPES, kind
    threading.Thread(target=_deliver, args=(set(uids), kind, title, body, data or {}),
                     daemon=True).start()
