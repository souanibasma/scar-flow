"""Accounts: email + password, Google (OpenID Connect), password reset, team approval.

Rules
- The first account is the owner and is active immediately.
- Any later account (email or Google) is created "pending": it sees nothing until the owner approves it in Settings → Team.
- Every private endpoint requires an active session (security.current_user).
"""
import base64
import hashlib
import json
import re
import secrets
import time
from datetime import timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import mailer, models as m
from .config import settings
from .db import utcnow
from .security import COOKIE, TTL, close_all_sessions, close_session, current_user, decrypt, encrypt, get_db, hash_password, open_session, owner, record_failure, throttle, token_hash, verify_password

router = APIRouter(prefix="/api/auth")
DB = Annotated[Session, Depends(get_db)]
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$"
RESET_TTL = timedelta(hours=1)
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
OAUTH_COOKIE = "scarflow_oauth"


def header(request: Request):
    """A custom header cannot be added cross-site without CORS approval: CSRF protection on every write."""
    if request.headers.get("x-scarflow") != "1":
        raise HTTPException(403, "Missing request header")


def password_rule(p: str) -> str:
    if len(p) < 10:
        raise ValueError("Use at least 10 characters")
    if not (re.search(r"[A-Za-z]", p) and re.search(r"[^A-Za-z]", p)):
        raise ValueError("Mix letters with numbers or symbols")
    return p


class Credentials(BaseModel):
    email: Annotated[str, Field(max_length=200, pattern=EMAIL)]
    password: Annotated[str, Field(max_length=200)]


class Signup(Credentials):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    _pw = field_validator("password")(classmethod(lambda cls, v: password_rule(v)))


class Forgot(BaseModel):
    email: Annotated[str, Field(max_length=200, pattern=EMAIL)]


class Reset(BaseModel):
    token: Annotated[str, Field(min_length=20, max_length=200)]
    password: Annotated[str, Field(max_length=200)]
    _pw = field_validator("password")(classmethod(lambda cls, v: password_rule(v)))


class ChangePassword(BaseModel):
    current: Annotated[str, Field(max_length=200)] = ""
    password: Annotated[str, Field(max_length=200)]
    _pw = field_validator("password")(classmethod(lambda cls, v: password_rule(v)))


def me(u: m.User) -> dict:
    return dict(id=u.id, name=u.name, email=u.email, role=u.role, hasPassword=u.password_hash is not None, google=u.google_sub is not None)


def set_cookie(resp: Response, token: str):
    resp.set_cookie(COOKIE, token, max_age=int(TTL.total_seconds()), httponly=True, samesite="lax", secure=settings().cookie_secure, path="/")


def new_user(s: Session, email: str, name: str, password_hash: str | None = None, google_sub: str | None = None) -> m.User:
    """The first account becomes the owner; the others wait for approval. Serialized so two first signups cannot both become owner."""
    s.execute(text("select pg_advisory_xact_lock(4242)"))
    first = s.scalar(select(func.count(m.User.id))) == 0
    u = m.User(email=email, name=name.strip()[:100] or email.split("@")[0], password_hash=password_hash, google_sub=google_sub, role="owner" if first else "member", status="active" if first else "pending")
    s.add(u)
    s.flush()
    return u


def outcome(s: Session, resp: Response, u: m.User) -> dict:
    """Signs in an active account; otherwise explains why not."""
    if u.status == "pending":
        s.commit()
        return dict(status="pending", user=None)
    if u.status == "disabled":
        s.commit()
        raise HTTPException(403, "This account has been disabled by the owner")
    set_cookie(resp, open_session(s, u))
    return dict(status="active", user=me(u))


@router.get("/status")
def status(request: Request, s: DB):
    try:
        user = me(current_user(request, s))
    except HTTPException:
        user = None
    return dict(user=user, hasAccounts=s.scalar(select(func.count(m.User.id))) > 0, google=settings().google_enabled, email=settings().smtp_enabled)


@router.post("/signup", dependencies=[Depends(header)])
def signup(d: Signup, request: Request, resp: Response, s: DB):
    throttle(f"signup:{request.client.host}", 10)
    record_failure(f"signup:{request.client.host}")  # counts attempts, successful or not
    email = d.email.lower().strip()
    if s.scalar(select(m.User.id).where(m.User.email == email)):
        raise HTTPException(409, "An account already exists with this email. Sign in instead.")
    u = new_user(s, email, d.name, password_hash=hash_password(d.password))
    return outcome(s, resp, u)


@router.post("/login", dependencies=[Depends(header)])
def login(d: Credentials, request: Request, resp: Response, s: DB):
    key = f"{request.client.host}:{d.email.lower()}"
    throttle(key)
    u = s.scalar(select(m.User).where(m.User.email == d.email.lower().strip()))
    if not verify_password(u.password_hash if u else None, d.password):
        record_failure(key)
        if u and u.password_hash is None and u.google_sub:
            raise HTTPException(401, "This account uses Google. Use “Continue with Google”, or set a password with “Forgot password”.")
        raise HTTPException(401, "Wrong email or password")
    return outcome(s, resp, u)


@router.post("/logout", dependencies=[Depends(header)])
def logout(request: Request, resp: Response, s: DB):
    close_session(s, request.cookies.get(COOKIE))
    resp.delete_cookie(COOKIE, path="/")
    return {}


@router.post("/forgot", dependencies=[Depends(header)])
def forgot(d: Forgot, request: Request, s: DB):
    """Always answers the same way, so it cannot be used to find out which emails have an account."""
    throttle(f"forgot:{request.client.host}", 5)
    record_failure(f"forgot:{request.client.host}")
    u = s.scalar(select(m.User).where(m.User.email == d.email.lower().strip()))
    if u and u.status != "disabled":
        token = secrets.token_urlsafe(32)
        s.add(m.PasswordReset(token_hash=token_hash(token), user_id=u.id, expires_at=utcnow() + RESET_TTL))
        s.commit()
        link = f"{settings().app_url}/reset-password?token={token}"
        mailer.send(u.email, "Reset your SCAR FLOW password", f"Hello {u.name},\n\nTo choose a new password, open this link within one hour:\n{link}\n\nIf you did not ask for this, ignore this email: your password stays the same.\n\nSCAR FLOW")
    return dict(ok=True, emailConfigured=settings().smtp_enabled)


@router.post("/reset", dependencies=[Depends(header)])
def reset(d: Reset, request: Request, s: DB):
    throttle(f"reset:{request.client.host}", 10)
    r = s.scalar(select(m.PasswordReset).where(m.PasswordReset.token_hash == token_hash(d.token)).with_for_update())
    if not r or r.used_at or r.expires_at < utcnow():
        record_failure(f"reset:{request.client.host}")
        raise HTTPException(400, "This link is invalid or has expired. Ask for a new one.")
    u = s.get(m.User, r.user_id)
    u.password_hash = hash_password(d.password)
    r.used_at = utcnow()
    close_all_sessions(s, u.id)  # signs out every device
    s.commit()
    return dict(ok=True)


@router.post("/password", dependencies=[Depends(header)])
def change_password(d: ChangePassword, request: Request, resp: Response, s: DB, u: m.User = Depends(current_user)):
    if u.password_hash is not None and not verify_password(u.password_hash, d.current):
        raise HTTPException(400, "Your current password is wrong")
    u.password_hash = hash_password(d.password)
    close_all_sessions(s, u.id)
    s.commit()
    set_cookie(resp, open_session(s, u))
    return dict(ok=True)


# ── Google (OpenID Connect, authorization code + PKCE) ───
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _redirect_uri() -> str:
    return f"{settings().app_url}/api/auth/google/callback"


@router.get("/google/start")
def google_start(mode: Literal["login", "signup"] = "login"):
    if not settings().google_enabled:
        raise HTTPException(404, "Google sign-in is not configured")
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    q = dict(client_id=settings().google_client_id, redirect_uri=_redirect_uri(), response_type="code", scope="openid email profile", state=state, nonce=nonce,
             code_challenge=_b64(hashlib.sha256(verifier.encode()).digest()), code_challenge_method="S256", prompt="select_account")
    resp = RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(q)}", 302)
    resp.set_cookie(OAUTH_COOKIE, encrypt(dict(state=state, nonce=nonce, verifier=verifier, mode=mode, t=time.time())), max_age=600, httponly=True, samesite="lax", secure=settings().cookie_secure, path="/api/auth/google")
    return resp


def _back(error: str | None = None, pending: bool = False) -> RedirectResponse:
    q = f"?error={error}" if error else "?pending=1" if pending else ""
    r = RedirectResponse(f"/login{q}" if (error or pending) else "/", 302)
    r.delete_cookie(OAUTH_COOKIE, path="/api/auth/google")
    return r


def google_identity(code: str, verifier: str, nonce: str, http: httpx.Client | None = None) -> dict:
    """Exchanges the code directly with Google over TLS, then checks the ID token's claims (OIDC Core §3.1.3.7)."""
    cfg = settings()
    http = http or httpx.Client(timeout=20)
    r = http.post(GOOGLE_TOKEN, data=dict(code=code, client_id=cfg.google_client_id, client_secret=cfg.google_client_secret, redirect_uri=_redirect_uri(), grant_type="authorization_code", code_verifier=verifier))
    if r.status_code != 200:
        raise ValueError("token")
    part = r.json()["id_token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com") or claims.get("aud") != cfg.google_client_id or claims.get("exp", 0) < time.time() or claims.get("nonce") != nonce:
        raise ValueError("claims")
    if not claims.get("email_verified") or not claims.get("email"):
        raise ValueError("unverified")
    return claims


@router.get("/google/callback")
def google_callback(request: Request, s: DB, code: str = "", state: str = "", error: str = ""):
    if not settings().google_enabled:
        raise HTTPException(404)
    try:
        saved = decrypt(request.cookies.get(OAUTH_COOKIE)) if request.cookies.get(OAUTH_COOKIE) else {}
    except HTTPException:
        saved = {}
    if error:
        return _back("google_cancelled")
    if not saved or not secrets.compare_digest(saved.get("state", ""), state) or time.time() - saved.get("t", 0) > 600 or not code:
        return _back("google_expired")
    try:
        c = google_identity(code, saved["verifier"], saved["nonce"])
    except (ValueError, KeyError, httpx.HTTPError):
        return _back("google_failed")
    email = c["email"].lower()
    u = s.scalar(select(m.User).where(m.User.google_sub == c["sub"])) or s.scalar(select(m.User).where(m.User.email == email))
    if u is None:
        u = new_user(s, email, c.get("name") or email.split("@")[0], google_sub=c["sub"])
    elif u.google_sub is None:
        u.google_sub = c["sub"]  # same verified email: link Google to the existing account
    elif u.google_sub != c["sub"]:
        return _back("google_mismatch")
    if u.status == "disabled":
        s.commit()
        return _back("disabled")
    if u.status == "pending":
        s.commit()
        return _back(pending=True)
    resp = _back()
    set_cookie(resp, open_session(s, u))
    return resp


# ── team (owner only) ────────────────────────────────────
@router.get("/team")
def team(s: DB, _: m.User = Depends(owner)):
    return [dict(me(u), status=u.status, createdAt=u.created_at.isoformat(), lastLoginAt=u.last_login_at.isoformat() if u.last_login_at else None) for u in s.scalars(select(m.User).order_by(m.User.id))]


class TeamAction(BaseModel):
    action: Literal["approve", "disable", "enable", "delete"]


@router.post("/team/{user_id}", dependencies=[Depends(header)])
def team_action(user_id: int, d: TeamAction, s: DB, o: m.User = Depends(owner)):
    u = s.get(m.User, user_id) or (_ for _ in ()).throw(HTTPException(404, "Not found"))
    if u.id == o.id:
        raise HTTPException(400, "You cannot change your own owner account")
    if d.action == "delete":
        s.delete(u)
    else:
        u.status = "disabled" if d.action == "disable" else "active"
        if u.status == "disabled":
            close_all_sessions(s, u.id)
    s.add(m.AuditLog(date=utcnow(), user=o.name, action=f"Account {d.action}", target=u.email))
    s.commit()
    return {}
