import base64
import hashlib
import json
import secrets
import time
from collections import defaultdict
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import models as m
from .config import settings
from .db import SessionLocal, utcnow

COOKIE = "scarflow_session"
TTL = timedelta(days=14)
_ph = PasswordHasher()
_DUMMY = _ph.hash("x")
_fails: dict[str, list[float]] = defaultdict(list)


def get_db():
    with SessionLocal() as s:
        yield s


def hash_password(p: str) -> str:
    return _ph.hash(p)


def verify_password(h: str | None, p: str) -> bool:
    try:
        return _ph.verify(h or _DUMMY, p) and h is not None
    except VerificationError:
        return False


def throttle(key: str, limit: int = 8):
    now = time.time()
    _fails[key] = [t for t in _fails[key] if now - t < 900]
    if len(_fails[key]) >= limit:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")


def record_failure(key: str):
    _fails[key].append(time.time())


def _h(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def token_hash(t: str) -> str:
    return _h(t)


def open_session(s: Session, user: m.User) -> str:
    token = secrets.token_urlsafe(32)
    user.last_login_at = utcnow()
    s.add(m.UserSession(token_hash=_h(token), user_id=user.id, expires_at=utcnow() + TTL))
    s.commit()
    return token


def close_session(s: Session, token: str | None):
    row = s.get(m.UserSession, _h(token)) if token else None
    if row:
        s.delete(row)
        s.commit()


def current_user(request: Request, s: Session = Depends(get_db)) -> m.User:
    # A custom header cannot be sent cross-site without CORS approval: CSRF protection on top of SameSite=Lax.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-scarflow") != "1":
        raise HTTPException(403, "Missing request header")
    token = request.cookies.get(COOKIE)
    row = s.get(m.UserSession, _h(token)) if token else None
    if not row or row.expires_at < utcnow():
        raise HTTPException(401, "Please sign in")
    u = s.get(m.User, row.user_id)
    if u.status != "active":
        raise HTTPException(401, "Your account is not active")
    return u


def owner(u: m.User = Depends(current_user)) -> m.User:
    if u.role != "owner":
        raise HTTPException(403, "Only the owner can do this")
    return u


def close_all_sessions(s: Session, user_id: int):
    s.execute(m.UserSession.__table__.delete().where(m.UserSession.user_id == user_id))


def _fernet():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings().app_secret_key.encode()).digest()))


def encrypt(d: dict) -> str:
    return _fernet().encrypt(json.dumps(d).encode()).decode()


def decrypt(t: str | None) -> dict:
    if not t:
        return {}
    try:
        return json.loads(_fernet().decrypt(t.encode()))
    except InvalidToken:
        raise HTTPException(409, "Stored credentials cannot be decrypted because APP_SECRET_KEY changed. Enter them again.")


def hint(v: str) -> str:
    return f"••••{v[-4:]}" if len(v) >= 12 else "••••"
