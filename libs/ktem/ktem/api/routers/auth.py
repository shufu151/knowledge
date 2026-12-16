from hashlib import sha256
import hmac
import bcrypt
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import re
import secrets
import smtplib
import ssl

from decouple import config
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from ktem.db.engine import engine
from ktem.db.models import User

from ..dependencies import current_user, require_admin
from ..models import AccountRecovery
from .. import task_store
from ..schemas import (
    AdminPasswordReset,
    Credentials,
    EmailRequest,
    EmailVerification,
    PasswordChange,
    PasswordReset,
    RegisterCredentials,
)

router = APIRouter(prefix="/auth", tags=["auth"])
EMAIL_CODE_LIFETIME = timedelta(minutes=10)


def _enforce_rate_limit(request: Request, action: str, subject: str, limit: int, window: int):
    client_host = request.client.host if request.client else "unknown"
    bucket = f"{action}:{client_host}:{subject}"
    if not task_store.consume_rate_limit(bucket, limit, window):
        raise HTTPException(
            status_code=429,
            detail="操作过于频繁，请稍后重试。",
            headers={"Retry-After": str(window)},
        )


def _legacy_password_hash(password: str) -> str:
    return sha256(password.encode("utf-8")).hexdigest()


def _password_hash(password: str) -> str:
    digest = sha256(password.encode("utf-8")).digest()
    return bcrypt.hashpw(digest, bcrypt.gensalt()).decode("ascii")


def _password_matches(password: str, stored: str) -> bool:
    if len(stored) == 64:
        return hmac.compare_digest(_legacy_password_hash(password), stored)
    try:
        digest = sha256(password.encode("utf-8")).digest()
        return bcrypt.checkpw(digest, stored.encode("ascii"))
    except (ValueError, TypeError):
        return False


def _normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized):
        raise HTTPException(422, "请输入有效的邮箱地址。")
    return normalized


def _email_code_hash(code: str) -> str:
    secret = config("KH_SESSION_SECRET", default="local-email-code-key-change-before-deployment")
    return hmac.new(secret.encode(), code.encode(), sha256).hexdigest()


def _send_email_code(email: str, code: str, purpose: str) -> None:
    host = config("KH_SMTP_HOST", default="")
    if not host:
        raise HTTPException(503, "邮件服务尚未配置。请配置 KH_SMTP_HOST 后再使用邮箱验证。")
    port = config("KH_SMTP_PORT", default=587, cast=int)
    username = config("KH_SMTP_USERNAME", default="")
    password = config("KH_SMTP_PASSWORD", default="")
    sender = config("KH_SMTP_FROM", default=username)
    use_ssl = config("KH_SMTP_SSL", default=False, cast=bool)
    starttls = config("KH_SMTP_STARTTLS", default=not use_ssl, cast=bool)
    message = EmailMessage()
    message["Subject"] = f"康尚知识问答助手{purpose}验证码"
    message["From"] = sender
    message["To"] = email
    message.set_content(
        f"您的{purpose}验证码为 {code}，10 分钟内有效。若非本人操作，请忽略此邮件。"
    )
    try:
        if use_ssl:
            server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
        with server:
            if starttls and not use_ssl:
                server.starttls(context=ssl.create_default_context())
            if username:
                server.login(username, password)
            server.send_message(message)
    except Exception as error:
        raise HTTPException(502, "验证码邮件发送失败，请检查 SMTP 配置。") from error


def _expiry_is_valid(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at > datetime.now(timezone.utc)


def user_payload(user: User) -> dict:
    return {"id": user.id, "username": user.username, "admin": bool(user.admin)}


@router.get("/me")
def me(response: Response, user: User = Depends(current_user)):
    response.headers["Cache-Control"] = "no-store"
    return user_payload(user)


@router.post("/login")
def login(payload: Credentials, request: Request):
    username = payload.username.strip().lower()
    _enforce_rate_limit(request, "login-account", username, 10, 900)
    _enforce_rate_limit(request, "login-ip", "all", 30, 900)
    with Session(engine) as session:
        user = session.execute(select(User).where(User.username_lower == username)).scalars().one_or_none()
        if user is None or not _password_matches(payload.password, user.password):
            user = None
    if user is None:
        raise HTTPException(status_code=401, detail="用户名或密码错误。")
    if len(user.password) == 64:
        with Session(engine) as session:
            account = session.get(User, user.id)
            if account:
                account.password = _password_hash(payload.password)
                session.add(account)
                session.commit()
    request.session["user_id"] = user.id
    return user_payload(user)


@router.post("/register", status_code=201)
def register(payload: RegisterCredentials, request: Request):
    _enforce_rate_limit(request, "register", "all", 20, 3600)
    if not config("KH_ENABLE_REGISTRATION", default=True, cast=bool):
        raise HTTPException(status_code=403, detail="当前未开放新用户注册。")
    username = payload.username.strip()
    normalized_username = username.lower()
    if not username:
        raise HTTPException(status_code=422, detail="用户名不能为空。")
    if payload.password != payload.password_confirm:
        raise HTTPException(status_code=422, detail="两次输入的密码不一致。")
    with Session(engine) as session:
        exists = session.exec(
            select(User.id).where(User.username_lower == normalized_username)
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="该用户名已存在。")
        first_user = session.exec(select(User.id)).first() is None
        user = User(
            username=username,
            username_lower=normalized_username,
            password=_password_hash(payload.password),
            admin=first_user,
        )
        session.add(user)
        try:
            session.commit()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(status_code=409, detail="该用户名已存在。") from error
        session.refresh(user)
    request.session["user_id"] = user.id
    return user_payload(user)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.put("/password", status_code=204)
def change_password(payload: PasswordChange, user: User = Depends(current_user)):
    password = payload.password
    if password != payload.password_confirm:
        raise HTTPException(422, "两次输入的新密码不一致。")
    if not 8 <= len(password) <= 256:
        raise HTTPException(422, "新密码须为 8 至 256 个字符。")
    with Session(engine) as session:
        account = session.get(User, user.id)
        if not account or not _password_matches(payload.current_password, account.password):
            raise HTTPException(403, "当前密码错误。")
        account.password = _password_hash(password)
        session.commit()


@router.get("/email")
def get_account_email(user: User = Depends(current_user)):
    with Session(engine) as session:
        contact = session.get(AccountRecovery, user.id)
        if contact is None or not contact.email_verified:
            return {"email": None, "verified": False}
        return {"email": contact.email, "verified": True}


@router.post("/email/verification")
def request_email_verification(
    payload: EmailRequest,
    user: User = Depends(current_user),
):
    email = _normalize_email(payload.email)
    code = f"{secrets.randbelow(1_000_000):06d}"
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        existing = session.execute(
            select(AccountRecovery).where(
                AccountRecovery.email == email,
                AccountRecovery.user_id != user.id,
            )
        ).scalars().first()
        if existing:
            raise HTTPException(409, "此邮箱已绑定其他账号。")
        contact = session.get(AccountRecovery, user.id)
        if contact is None:
            contact = AccountRecovery(user_id=user.id)
        contact.pending_email = email
        contact.verification_hash = _email_code_hash(code)
        contact.verification_expires = now + EMAIL_CODE_LIFETIME
        session.add(contact)
        session.commit()
    _send_email_code(email, code, "邮箱绑定")
    return {"sent": True, "expires_in_seconds": int(EMAIL_CODE_LIFETIME.total_seconds())}


@router.post("/email/verify")
def verify_account_email(
    payload: EmailVerification,
    user: User = Depends(current_user),
):
    email = _normalize_email(payload.email)
    with Session(engine) as session:
        contact = session.get(AccountRecovery, user.id)
        if (
            contact is None
            or contact.pending_email != email
            or not _expiry_is_valid(contact.verification_expires)
            or not hmac.compare_digest(contact.verification_hash or "", _email_code_hash(payload.code))
        ):
            raise HTTPException(400, "验证码无效或已过期，请重新获取。")
        contact.email = email
        contact.email_verified = True
        contact.pending_email = None
        contact.verification_hash = None
        contact.verification_expires = None
        session.add(contact)
        session.commit()
    return {"email": email, "verified": True}


@router.post("/password/reset/request")
def request_password_reset(payload: EmailRequest):
    email = _normalize_email(payload.email)
    with Session(engine) as session:
        contact = session.execute(
            select(AccountRecovery).where(
                AccountRecovery.email == email,
                AccountRecovery.email_verified.is_(True),
            )
        ).scalars().one_or_none()
        if contact is None:
            return {"sent": True}
        code = f"{secrets.randbelow(1_000_000):06d}"
        contact.reset_hash = _email_code_hash(code)
        contact.reset_expires = datetime.now(timezone.utc) + EMAIL_CODE_LIFETIME
        session.add(contact)
        session.commit()
    _send_email_code(email, code, "密码重置")
    return {"sent": True}


@router.post("/password/reset")
def reset_password_with_email(payload: PasswordReset):
    email = _normalize_email(payload.email)
    if payload.password != payload.password_confirm:
        raise HTTPException(422, "两次输入的新密码不一致。")
    with Session(engine) as session:
        contact = session.execute(
            select(AccountRecovery).where(
                AccountRecovery.email == email,
                AccountRecovery.email_verified.is_(True),
            )
        ).scalars().one_or_none()
        if (
            contact is None
            or not _expiry_is_valid(contact.reset_expires)
            or not hmac.compare_digest(contact.reset_hash or "", _email_code_hash(payload.code))
        ):
            raise HTTPException(400, "验证码无效或已过期，请重新获取。")
        account = session.get(User, contact.user_id)
        if account is None:
            raise HTTPException(404, "找不到此账号。")
        account.password = _password_hash(payload.password)
        contact.reset_hash = None
        contact.reset_expires = None
        session.add(account)
        session.add(contact)
        session.commit()
    return {"updated": True}


@router.get("/users")
def list_users(admin: User = Depends(require_admin)):
    with Session(engine) as session:
        users = session.execute(select(User).order_by(User.username_lower)).scalars().all()
    return [user_payload(user) for user in users]


@router.put("/users/{user_id}/password")
def admin_reset_password(
    user_id: str,
    payload: AdminPasswordReset,
    admin: User = Depends(require_admin),
):
    with Session(engine) as session:
        target = session.get(User, user_id)
        if target is None:
            raise HTTPException(404, "找不到此用户。")
        target.password = _password_hash(payload.password)
        session.add(target)
        session.commit()
    return {"id": user_id, "updated": True}
