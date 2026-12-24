from typing import Generator, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.db.session import SessionLocal, get_db
from app.core.config import settings
from app.core.security import get_password_hash, verify_password
from app.models.entities import User, Role, Faculty

PRIMARY_ADMIN_EMAIL = settings.SUPER_ADMIN_EMAIL

def _ensure_primary_admin(db: Session) -> Optional[User]:
    user = db.query(User).filter(User.email == PRIMARY_ADMIN_EMAIL).first()
    admin_role = db.query(Role).filter(Role.name == "ADMIN").first()
    if user:
        changed = False
        if not user.is_active:
            user.is_active = True
            changed = True
        if admin_role and user.role_id != admin_role.id:
            user.role_id = admin_role.id
            changed = True
        if not verify_password(settings.SUPER_ADMIN_PASSWORD, user.hashed_password):
            user.hashed_password = get_password_hash(settings.SUPER_ADMIN_PASSWORD)
            changed = True
        if changed:
            db.commit()
            db.refresh(user)
        return user
    if admin_role:
        user = User(
            email=PRIMARY_ADMIN_EMAIL,
            full_name=settings.SUPER_ADMIN_NAME,
            hashed_password=get_password_hash(settings.SUPER_ADMIN_PASSWORD),
            role_id=admin_role.id,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    return None

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False)

def get_current_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(oauth2_scheme)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials. Please sign in.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token or not token.strip():
        raise credentials_exception

    clean_token = token.strip()
    if clean_token.lower().startswith("bearer "):
        clean_token = clean_token[7:].strip()

    # 1. Try decoding with institutional SECRET_KEY
    payload = None
    try:
        payload = jwt.decode(clean_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        payload = None

    if payload is not None:
        try:
            sub_val = payload.get("sub")
            email_val = payload.get("email")
            if sub_val is not None:
                if str(sub_val).isdigit():
                    user = db.query(User).filter(User.id == int(sub_val)).first()
                    if user and user.is_active:
                        return user
                elif "@" in str(sub_val):
                    user = db.query(User).filter(User.email == str(sub_val).strip().lower()).first()
                    if user and user.is_active:
                        return user
            if email_val:
                user = db.query(User).filter(User.email == str(email_val).strip().lower()).first()
                if user and user.is_active:
                    return user
        except SQLAlchemyError as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Database unavailable while validating credentials: {e.__class__.__name__}",
            )

    # 2. Try decoding claims from Firebase ID token or external JWT
    unverified_claims = None
    try:
        unverified_claims = jwt.get_unverified_claims(clean_token)
    except JWTError:
        unverified_claims = None

    if unverified_claims is not None:
        try:
            email = unverified_claims.get("email") or unverified_claims.get("sub")
            if email and isinstance(email, str) and "@" in email:
                norm_email = email.strip().lower()
                if norm_email == PRIMARY_ADMIN_EMAIL:
                    admin_user = _ensure_primary_admin(db)
                    if admin_user:
                        return admin_user
                user = db.query(User).filter(User.email == norm_email).first()
                if user and user.is_active:
                    return user
        except SQLAlchemyError as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Database unavailable while validating credentials: {e.__class__.__name__}",
            )

    raise credentials_exception

def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.role or current_user.role.name != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required for this operation."
        )
    return current_user

