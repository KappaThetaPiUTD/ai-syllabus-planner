from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import create_reset_token, create_token, get_current_user, hash_password, read_reset_token, verify_password
from ..config import get_settings
from ..database import get_db
from ..models import User
from ..schemas import ForgotIn, LoginIn, PreferencesIn, ResetIn, SignupIn, TokenOut, UserOut
from ..services import gcal, limits, mailer
from .common import user_out

router = APIRouter(prefix="/api/auth", tags=["auth"])
settings = get_settings()


@router.post("/signup", response_model=TokenOut)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "Please enter a valid email")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(400, "An account with this email already exists. Log in instead, or reset your password.")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=create_token(user.id), user=user_out(user))


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is not None and not user.password_hash:
        raise HTTPException(401, "This account signs in with Google. Use Continue with Google, or reset your password to add one.")
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password")
    return TokenOut(access_token=create_token(user.id), user=user_out(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.patch("/me", response_model=UserOut)
def update_preferences(body: PreferencesIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.share_grades_with_ai is not None:
        user.share_grades_with_ai = body.share_grades_with_ai
    db.commit()
    return user_out(user)


@router.get("/options")
def options():
    """Which sign-in extras this server supports, so the login page can show the right buttons."""
    return {"google": settings.google_enabled, "email_reset": settings.email_enabled}


# ---------------------------------------------------------------- forgot / reset password

@router.post("/forgot")
def forgot(body: ForgotIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    # Same answer whether or not the account exists, so this can't be used to find accounts.
    ok = {"ok": True, "email_enabled": settings.email_enabled}
    if limits.cooldown(f"forgot:{email}", 120):
        return ok
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        return ok
    link = f"{settings.frontend_url.rstrip('/')}/reset-password?token={create_reset_token(user)}"
    text = (
        f"Hi{' ' + user.name.split()[0] if user.name else ''},\n\n"
        "Someone asked to reset the password for your AI Syllabus Planner account.\n"
        f"Choose a new password here (the link works for 30 minutes, once):\n\n{link}\n\n"
        "If this wasn't you, ignore this email; your password stays the same."
    )
    background.add_task(mailer.send, user.email, "Reset your Syllabus Planner password", text)
    return ok


@router.post("/reset", response_model=TokenOut)
def reset(body: ResetIn, db: Session = Depends(get_db)):
    user = read_reset_token(body.token, db)
    user.password_hash = hash_password(body.password)
    db.commit()
    return TokenOut(access_token=create_token(user.id), user=user_out(user))


# ---------------------------------------------------------------- Sign in with Google

@router.get("/google")
def google_login_url():
    if not settings.google_enabled:
        raise HTTPException(400, "Google sign-in isn't set up on this server.")
    state = create_token(0, purpose="google_login", minutes=10)
    return {"url": gcal.build_login_url(state)}
