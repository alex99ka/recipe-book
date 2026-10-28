"""Who is calling the API, and which households they are in.

Identity and households both come from the to-do app's Firebase project
(alex-todo-shopping), so one Google account and one household serve both apps.
This module reads from Firebase, and writes one thing (write_friends):

  - Firebase Auth: the app sends a Google-backed ID token; we verify it.
  - Firestore `households/{id}` ({name, ownerUid, memberUids, createdAt}): read
    with the Admin SDK to find the caller's households. Creating, inviting and
    leaving stay in the to-do app, whose security rules own those writes.

  - Firestore `friends/{uid}.people`: the recipe book's friendships, mirrored
    for the to-do app (its `mates` field is the to-do notifier's).
  - Firestore `invites/{id}` and `lists/{id}`: a to-do list invite, read to
    befriend whoever sent it (api.friend_from_invite).

The service account (GOOGLE_APPLICATION_CREDENTIALS) needs roles/datastore.user
for the friends mirror, and "Firebase Cloud Messaging API Admin" for push.py.
"""
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

FIREBASE_PROJECT = os.environ.get("FIREBASE_PROJECT", "alex-todo-shopping")
# Comma-separated Firebase uids that may use the API without being in a
# household, are exempt from the monthly cap, and see orphaned recipes.
ADMIN_UIDS = {u.strip() for u in os.environ.get("ADMIN_UIDS", "").split(",") if u.strip()}

_app = None
_app_lock = threading.Lock()


def _firebase():
    """The Admin SDK app, initialised on first use so importing this module (and
    running the LAN-only parts of the server) never needs credentials."""
    global _app
    with _app_lock:
        if _app is None:
            import firebase_admin
            _app = firebase_admin.initialize_app(options={"projectId": FIREBASE_PROJECT})
        return _app


@dataclass
class User:
    uid: str
    email: str = ""
    name: str = ""
    picture: str = ""


@dataclass
class Household:
    id: str
    name: str
    created_at: str          # ISO timestamp; part of the book key (see books.py)
    owner_uid: str = ""
    member_uids: list = field(default_factory=list)


class AuthError(Exception):
    pass


# ID tokens live an hour. Verifying with check_revoked costs a call to Google,
# so each token is checked once and then trusted for a few minutes: a revoked
# account loses access within that window rather than instantly.
_TOKEN_TTL = 300
_token_cache: dict[str, tuple[float, User]] = {}
_cache_lock = threading.Lock()


def verify_token(token: str) -> User:
    """A verified user for a Firebase ID token, or AuthError."""
    now = time.monotonic()
    with _cache_lock:
        hit = _token_cache.get(token)
        if hit and hit[0] > now:
            return hit[1]
    from firebase_admin import auth
    try:
        # A tablet whose clock runs a little off still gets in (60 s is the SDK's maximum).
        claims = auth.verify_id_token(token, app=_firebase(), check_revoked=True,
                                      clock_skew_seconds=60)
    except Exception as e:  # expired, revoked, malformed, wrong project...
        raise AuthError(str(e)) from e
    user = User(uid=claims["uid"], email=claims.get("email", ""),
                name=claims.get("name", ""), picture=claims.get("picture", ""))
    with _cache_lock:
        if len(_token_cache) > 1000:          # tokens expire; don't grow forever
            _token_cache.clear()
        _token_cache[token] = (now + _TOKEN_TTL, user)
    return user


# Household membership changes rarely, and every API call needs it.
_HOUSEHOLD_TTL = 60
_household_cache: dict[str, tuple[float, list[Household]]] = {}


def households_for(uid: str) -> list[Household]:
    """Every household the user is a member of, oldest first."""
    now = time.monotonic()
    with _cache_lock:
        hit = _household_cache.get(uid)
        if hit and hit[0] > now:
            return hit[1]
    from firebase_admin import firestore
    client = firestore.client(app=_firebase())
    docs = (client.collection("households")
            .where(filter=firestore.FieldFilter("memberUids", "array_contains", uid))
            .stream())
    result = []
    for d in docs:
        data = d.to_dict() or {}
        created = data.get("createdAt")
        result.append(Household(
            id=d.id,
            name=data.get("name") or "",
            created_at=created.isoformat() if hasattr(created, "isoformat") else str(created or ""),
            owner_uid=data.get("ownerUid", ""),
            member_uids=list(data.get("memberUids") or []),
        ))
    result.sort(key=lambda h: h.created_at)
    with _cache_lock:
        _household_cache[uid] = (now + _HOUSEHOLD_TTL, result)
    return result


def forget(uid: Optional[str] = None):
    """Drop cached households (all, or one user's). For tests and after changes."""
    with _cache_lock:
        if uid is None:
            _household_cache.clear()
            _token_cache.clear()
        else:
            _household_cache.pop(uid, None)


def is_admin(uid: str) -> bool:
    return uid in ADMIN_UIDS


def _db():
    from firebase_admin import firestore
    return firestore.client(app=_firebase())


def write_friends(uid: str, people: dict[str, dict]):
    """Replaces friends/{uid}.people, leaving the rest of the doc alone."""
    _db().collection("friends").document(uid).set({"people": people}, merge=["people"])


def read_doc(collection: str, doc_id: str) -> Optional[dict]:
    snap = _db().collection(collection).document(doc_id).get()
    return snap.to_dict() if snap.exists else None


def auth_user(uid: str) -> Optional[User]:
    """A Firebase account by uid, for someone who never opened the recipe book."""
    from firebase_admin import auth
    try:
        u = auth.get_user(uid, app=_firebase())
    except auth.UserNotFoundError:
        return None
    return User(uid=u.uid, email=u.email or "", name=u.display_name or "")
