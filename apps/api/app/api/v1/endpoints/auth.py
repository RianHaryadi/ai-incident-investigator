"""Single operator account, opaque cookies, and database-backed revocation."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import ApiError
from app.models import DashboardSession

router = APIRouter(prefix="/auth", include_in_schema=False)
COOKIE = "investigator_session"
SESSION_SECONDS = 8 * 60 * 60


def _configured() -> bool:
    settings = get_settings()
    user = settings.dashboard_basic_auth_user or ""
    password = settings.dashboard_basic_auth_password or ""
    if not user and not password and settings.app_env == "local":
        return False
    try:
        public = urlsplit(settings.dashboard_public_url or "")
        public.port
    except ValueError:
        raise ApiError("DASHBOARD_NOT_CONFIGURED", "Invalid dashboard origin", status_code=503) from None
    if (
        not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", user)
        or len(password) < 12
        or public.scheme not in {"http", "https"}
        or not public.hostname
        or public.username
        or public.password
        or public.path not in {"", "/"}
        or public.query
        or public.fragment
        or (public.scheme == "http" and public.hostname not in {"localhost", "127.0.0.1", "::1"})
    ):
        raise ApiError("DASHBOARD_NOT_CONFIGURED", "Dashboard login is not configured safely", status_code=503)
    return True


def _credential_version() -> str:
    settings = get_settings()
    return hmac.new(
        (settings.operator_api_key or "").encode(),
        f"{settings.dashboard_basic_auth_user}\0{settings.dashboard_basic_auth_password}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _token_hash(request: Request) -> str | None:
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return hashlib.sha256(token.encode()).hexdigest()


def _require_session(request: Request, db: Session) -> None:
    if not _configured():
        return
    token_hash = _token_hash(request)
    session = db.get(DashboardSession, token_hash) if token_hash else None
    if (
        session is None
        or session.expires_at <= datetime.now(timezone.utc)
        or not hmac.compare_digest(session.credential_version, _credential_version())
    ):
        raise ApiError("LOGIN_REQUIRED", "Sign in to continue", status_code=401)


def _same_origin(request: Request) -> None:
    public = urlsplit(get_settings().dashboard_public_url or str(request.base_url))
    expected = f"{public.scheme}://{public.netloc}"
    if request.headers.get("origin", "").rstrip("/") != expected:
        raise ApiError("INVALID_ORIGIN", "Request origin is not allowed", status_code=403)


def _secure_cookie() -> bool:
    settings = get_settings()
    if settings.dashboard_cookie_secure is not None:
        return settings.dashboard_cookie_secure
    return urlsplit(settings.dashboard_public_url or "").scheme == "https"


def enforce_dashboard_access(request: Request, db: Session = Depends(get_db)) -> None:
    if request.method in {"GET", "HEAD"}:
        expected = get_settings().operator_api_key
        provided = request.headers.get("X-Operator-Key", "")
        if expected and hmac.compare_digest(provided.encode(), expected.encode()):
            return
        _require_session(request, db)
    elif request.cookies.get(COOKIE):
        _same_origin(request)
        _require_session(request, db)


@router.get("/check", status_code=204)
def check(request: Request, db: Session = Depends(get_db)) -> Response:
    _require_session(request, db)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/login")
async def login(request: Request, db: Session = Depends(get_db)) -> Response:
    if not _configured():
        raise ApiError("DASHBOARD_NOT_CONFIGURED", "Dashboard login is not configured", status_code=503)
    _same_origin(request)
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/x-www-form-urlencoded":
        raise ApiError("INVALID_LOGIN", "Submit the sign-in form", status_code=400)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 4096:
            raise ApiError("PAYLOAD_TOO_LARGE", "Sign-in form is too large", status_code=413)
    try:
        fields = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=2)
    except (ValueError, UnicodeError):
        raise ApiError("INVALID_LOGIN", "Invalid sign-in form", status_code=400) from None
    settings = get_settings()
    valid = hmac.compare_digest(fields.get("username", [""])[0].encode(), (settings.dashboard_basic_auth_user or "").encode())
    valid &= hmac.compare_digest(fields.get("password", [""])[0].encode(), (settings.dashboard_basic_auth_password or "").encode())
    if not valid:
        return RedirectResponse("/login?error=invalid", status_code=303, headers={"Cache-Control": "no-store"})

    now = datetime.now(timezone.utc)
    db.execute(delete(DashboardSession).where(DashboardSession.expires_at <= now))
    old_hash = _token_hash(request)
    if old_hash:
        db.execute(delete(DashboardSession).where(DashboardSession.token_hash == old_hash))
    token = secrets.token_urlsafe(32)
    db.add(DashboardSession(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        credential_version=_credential_version(),
        expires_at=now + timedelta(seconds=SESSION_SECONDS),
    ))
    db.commit()
    response = RedirectResponse("/incidents", status_code=303, headers={"Cache-Control": "no-store"})
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=_secure_cookie(), samesite="strict", path="/")
    return response


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    _same_origin(request)
    token_hash = _token_hash(request)
    if token_hash:
        db.execute(delete(DashboardSession).where(DashboardSession.token_hash == token_hash))
        db.commit()
    response = RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=_secure_cookie(), samesite="strict")
    return response
