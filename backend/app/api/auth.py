"""Authentication and user management endpoints."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_optional_user, verify_csrf
from app.core.client_ip import resolve_client_ip
from app.core.config import settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import (
    create_access_token,
    generate_csrf_token,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.db.session import get_db
from app.models.list_entry import ListEntry
from app.models.rec_feedback import RecFeedback
from app.models.user import User
from app.schemas.errors import ApiErrorResponse
from app.schemas.user import (
    AuthProvidersResponse,
    CsrfTokenResponse,
    ForgotPasswordRequest,
    GoogleLinkRequest,
    ResetPasswordRequest,
    TasteProfileRequest,
    TasteProfileResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    UserUpdateRequest,
    VerificationRequiredResponse,
    VerifyEmailRequest,
    VerifyEmailResponse,
)
from app.services.email import send_email_safely
from app.services.email_tokens import consume_token, issue_token
from app.services.oauth import GoogleOAuthService, is_google_oauth_configured
from app.services.rec_events import user_events

router = APIRouter(prefix="/auth", tags=["auth"])


def get_client_ip(request: Request) -> str:
    """Return the client IP, honoring X-Forwarded-For only from trusted proxies."""
    return resolve_client_ip(
        request.client.host if request.client else None,
        request.headers.get("X-Forwarded-For"),
    )


async def queue_verification_email(
    db: AsyncSession, user: User, background: BackgroundTasks
) -> None:
    """Issue an email verification token and queue the message."""
    token = await issue_token(
        db,
        user,
        "email_verify",
        timedelta(hours=settings.EMAIL_VERIFY_TTL_HOURS),
    )
    link = f"{settings.FRONTEND_URL}/verify-email?token={token}"
    background.add_task(
        send_email_safely,
        user.email,
        "Confirm your AniMatch email",
        f"Confirm your email address:\n\n{link}\n\n"
        f"This link expires in {settings.EMAIL_VERIFY_TTL_HOURS} hours.",
    )


async def delete_stale_unverified(db: AsyncSession) -> None:
    """Free addresses whose owner never confirmed.

    These accounts could never sign in, so they hold no data. Runs on sign-up, the
    only time a taken address matters, so no scheduled job is needed.
    """
    cutoff = datetime.now(UTC) - timedelta(days=settings.UNVERIFIED_ACCOUNT_DAYS)
    await db.execute(
        delete(User).where(
            User.email_verified_at.is_(None),
            User.google_sub.is_(None),
            User.created_at >= settings.EMAIL_VERIFICATION_REQUIRED_SINCE,
            User.created_at < cutoff,
        )
    )
    await db.commit()


def require_linkable(user: User, google_email: str) -> None:
    """Only a proven owner may link Google; anyone can register someone else's email."""
    if user.email_verified_at is None and user.email != google_email.lower().strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirm your email address before connecting a different Google account.",
        )


def set_auth_cookies(
    response: Response, user_id: int, user_email: str, session_version: int = 0
) -> str:
    """Sets secure httpOnly session cookie and readable CSRF token cookie."""
    access_token = create_access_token(
        {"sub": str(user_id), "email": user_email, "sv": session_version}
    )
    csrf_token = generate_csrf_token()
    is_prod = settings.ENVIRONMENT == "production"

    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=access_token,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=is_prod,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
        secure=is_prod,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    return csrf_token


def clear_auth_cookies(response: Response) -> None:
    """Clears session and CSRF cookies."""
    is_prod = settings.ENVIRONMENT == "production"
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=is_prod,
    )
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
        secure=is_prod,
    )


@router.get("/csrf", response_model=CsrfTokenResponse)
async def get_csrf_token(response: Response) -> CsrfTokenResponse:
    """Generates and sets a new CSRF token cookie."""
    csrf_token = generate_csrf_token()
    is_prod = settings.ENVIRONMENT == "production"
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
        secure=is_prod,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    return CsrfTokenResponse(csrf_token=csrf_token)


@router.get("/providers", response_model=AuthProvidersResponse)
async def get_auth_providers() -> AuthProvidersResponse:
    """Returns which external authentication providers are configured."""
    return AuthProvidersResponse(google=is_google_oauth_configured())


@router.post(
    "/register",
    response_model=UserResponse | VerificationRequiredResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: UserRegisterRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse | VerificationRequiredResponse:
    """Registers a new user; signs them in unless the email must be confirmed first."""
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip, email=payload.email)

    try:
        validate_password_strength(payload.password)
    except ValueError as err:
        auth_rate_limiter.record_failure(ip=client_ip, email=payload.email)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(err),
        ) from err

    if settings.email_verification_required:
        await delete_stale_unverified(db)

    # Check if user already exists
    existing_result = await db.execute(select(User).where(User.email == payload.email))
    if existing_result.scalar_one_or_none():
        auth_rate_limiter.record_failure(ip=client_ip, email=payload.email)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists.",
        )

    display_name = payload.display_name or payload.email.split("@")[0]
    password_hash = hash_password(payload.password)

    user = User(
        email=payload.email,
        password_hash=password_hash,
        google_sub=None,
        display_name=display_name,
        show_mature=False,
        taste_profile=None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    auth_rate_limiter.record_success(ip=client_ip, email=payload.email)
    await queue_verification_email(db, user, background)
    if settings.email_verification_required:
        return VerificationRequiredResponse(email=user.email)
    set_auth_cookies(response, user.id, user.email, user.session_version)

    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=UserResponse,
    responses={
        403: {
            "model": ApiErrorResponse,
            "description": "The password is right but the email is not confirmed.",
        }
    },
)
async def login(
    payload: UserLoginRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse | JSONResponse:
    """Authenticates a user with email and password using constant-time verification."""
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip, email=payload.email)

    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()

    is_valid = verify_password(payload.password, user.password_hash if user else None)

    if not user or not is_valid:
        auth_rate_limiter.record_failure(ip=client_ip, email=payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Checked after the password, so it says nothing to someone guessing. Failures are
    # not cleared here, or signing in would reset the limit on resending the link.
    if settings.email_verification_required and user.email_verified_at is None:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "detail": "Confirm your email first. Use the link we emailed you.",
                "code": "email_unverified",
            },
        )

    auth_rate_limiter.record_success(ip=client_ip, email=payload.email)
    set_auth_cookies(response, user.id, user.email, user.session_version)

    return UserResponse.model_validate(user)


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, str]:
    """Email a password reset link. The response never reveals if the account exists."""
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip, email=payload.email)
    # Every request counts toward the limit so the endpoint cannot be used to spam.
    auth_rate_limiter.record_failure(ip=client_ip, email=payload.email)

    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()
    if user:
        token = await issue_token(
            db,
            user,
            "password_reset",
            timedelta(minutes=settings.PASSWORD_RESET_TTL_MINUTES),
        )
        link = f"{settings.FRONTEND_URL}/reset-password?token={token}"
        background.add_task(
            send_email_safely,
            user.email,
            "Reset your AniMatch password",
            f"Use this link to choose a new password:\n\n{link}\n\n"
            f"It expires in {settings.PASSWORD_RESET_TTL_MINUTES} minutes. "
            "If you did not ask for this, you can ignore this email.",
        )
    return {"message": "If an account exists for that email, a reset link was sent."}


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, str]:
    """Set a new password using a valid reset token."""
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip)

    try:
        validate_password_strength(payload.password)
    except ValueError as err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)
        ) from err

    user = await consume_token(db, payload.token, "password_reset")
    if user is None:
        auth_rate_limiter.record_failure(ip=client_ip)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired.",
        )
    user.password_hash = hash_password(payload.password)
    # Invalidate every session issued before the reset.
    user.session_version += 1
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
        # Whoever linked Google before the address was proven may not be its owner.
        user.google_sub = None
    await db.commit()
    return {"message": "Password updated. You can now sign in."}


@router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    response: Response,
    current_user: Annotated[User | None, Depends(get_optional_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> VerifyEmailResponse:
    """Confirm an email address using a verification token.

    When confirming is required it also signs the user in, but never replaces an
    existing session: a link from someone else must not switch accounts.
    """
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip)

    user = await consume_token(db, payload.token, "email_verify")
    if user is None:
        auth_rate_limiter.record_failure(ip=client_ip)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This verification link is invalid or has expired.",
        )
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
    await db.commit()
    if not settings.email_verification_required or current_user is not None:
        return VerifyEmailResponse(message="Email verified.")
    set_auth_cookies(response, user.id, user.email, user.session_version)
    return VerifyEmailResponse(
        message="Email verified.", user=UserResponse.model_validate(user)
    )


@router.post("/request-verification")
async def request_verification(
    payload: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, str]:
    """Resend the link while signed out. Never reveals if the account exists."""
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip, email=payload.email)
    auth_rate_limiter.record_failure(ip=client_ip, email=payload.email)
    user = await db.scalar(select(User).where(User.email == payload.email))
    if user is not None and user.email_verified_at is None:
        await queue_verification_email(db, user, background)
    return {"message": "If that account needs confirming, a new link was sent."}


@router.post("/resend-verification")
async def resend_verification(
    request: Request,
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> dict[str, str]:
    """Send a fresh verification email to the signed-in user."""
    if current_user.email_verified_at is not None:
        return {"message": "Email already verified."}
    client_ip = get_client_ip(request)
    auth_rate_limiter.check_rate_limit(ip=client_ip, email=current_user.email)
    auth_rate_limiter.record_failure(ip=client_ip, email=current_user.email)
    await queue_verification_email(db, current_user, background)
    return {"message": "Verification email sent."}


@router.post("/logout")
async def logout(
    response: Response,
    _: Annotated[None, Depends(verify_csrf)],
) -> dict[str, str]:
    """Logs out the user by clearing session and CSRF cookies."""
    clear_auth_cookies(response)
    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse | None)
async def get_me(
    current_user: Annotated[User | None, Depends(get_optional_user)],
) -> UserResponse | None:
    """Returns the current profile, or null when there is no signed-in user."""
    return UserResponse.model_validate(current_user) if current_user else None


@router.patch("/me", response_model=UserResponse)
async def update_me(
    payload: UserUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> UserResponse:
    """Updates the profile settings for the currently authenticated user."""
    if payload.display_name is not None:
        current_user.display_name = payload.display_name
    if payload.show_mature is not None:
        current_user.show_mature = payload.show_mature

    await db.commit()
    await db.refresh(current_user)
    return UserResponse.model_validate(current_user)


@router.put("/me/taste-profile", response_model=TasteProfileResponse)
async def put_taste_profile(
    payload: TasteProfileRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> TasteProfileResponse:
    """Saves the user's quiz answers and liked titles to their taste profile.

    Validates:
    - liked_ids: exist in catalog, max 5, no duplicates
    - quiz_answers: valid question/answer IDs against quiz.json
    - Nothing else is stored
    """
    # Validate liked_ids exist in catalog
    if payload.liked_ids:
        from app.models.anime import Anime

        stmt = select(Anime.id).where(Anime.id.in_(payload.liked_ids))
        result = await db.execute(stmt)
        found_ids = {row[0] for row in result.fetchall()}
        missing = set(payload.liked_ids) - found_ids
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"One or more liked_ids not found in catalog: {sorted(missing)}",
            )

    # Store only quiz_answers and liked_ids
    taste_prof = {}
    if payload.quiz_answers:
        taste_prof["quiz_answers"] = payload.quiz_answers
    if payload.liked_ids:
        taste_prof["liked_ids"] = payload.liked_ids

    current_user.taste_profile = taste_prof if taste_prof else None
    await db.commit()
    await db.refresh(current_user)

    return TasteProfileResponse(
        quiz_answers=(
            current_user.taste_profile.get("quiz_answers")
            if current_user.taste_profile
            else None
        ),
        liked_ids=(
            current_user.taste_profile.get("liked_ids", [])
            if current_user.taste_profile
            else []
        ),
    )


@router.get("/me/taste-profile", response_model=TasteProfileResponse)
async def get_taste_profile(
    current_user: Annotated[User, Depends(get_current_user)],
) -> TasteProfileResponse:
    """Returns the current user's taste profile, or an empty profile if not set."""
    if current_user.taste_profile:
        return TasteProfileResponse(
            quiz_answers=current_user.taste_profile.get("quiz_answers"),
            liked_ids=current_user.taste_profile.get("liked_ids", []),
        )
    return TasteProfileResponse()


@router.get("/me/export")
async def export_me(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> JSONResponse:
    """Download the signed-in user's own data as a JSON file."""
    result = await db.execute(
        select(ListEntry)
        .where(ListEntry.user_id == current_user.id)
        .order_by(ListEntry.added_at, ListEntry.id)
    )
    entries = [
        {
            "anime_id": entry.anime_id,
            "title": (
                entry.anime.title_english
                or entry.anime.title_romaji
                or entry.anime.title_native
            ),
            "status": entry.status,
            "rating": entry.rating,
            "progress": entry.progress,
            "source": entry.source,
            "added_at": entry.added_at.isoformat(),
            "updated_at": entry.updated_at.isoformat(),
        }
        for entry in result.scalars().all()
    ]
    hidden = await db.execute(
        select(RecFeedback.anime_id)
        .where(RecFeedback.user_id == current_user.id)
        .order_by(RecFeedback.anime_id)
    )
    data = {
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {
            "email": current_user.email,
            "display_name": current_user.display_name,
            "show_mature": current_user.show_mature,
            "email_verified": current_user.email_verified_at is not None,
            "google_linked": current_user.google_sub is not None,
            "created_at": current_user.created_at.isoformat(),
        },
        "taste_profile": current_user.taste_profile,
        "list": entries,
        "not_interested_anime_ids": list(hidden.scalars().all()),
        "recommendation_events": await user_events(db, current_user.id),
    }
    return JSONResponse(
        data,
        headers={
            "Content-Disposition": 'attachment; filename="animatch-export.json"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/me")
async def delete_me(
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> dict[str, str]:
    """Deletes the current user account and clears session cookies.

    List entries cascade delete via FK. Taste profile is cleared.
    """
    current_user.taste_profile = None
    await db.delete(current_user)
    await db.commit()
    clear_auth_cookies(response)
    return {"message": "Account deleted successfully"}


@router.get("/google/login")
async def google_login(request: Request):
    """Initiates Google OAuth authentication redirect."""
    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth is not configured",
        )
    client = GoogleOAuthService.get_client()
    return await client.authorize_redirect(request, settings.GOOGLE_REDIRECT_URI)


@router.post("/google/link", response_model=UserResponse)
async def link_google_account(
    payload: GoogleLinkRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[None, Depends(verify_csrf)],
) -> UserResponse:
    """Links a Google account to the currently authenticated user from Settings."""
    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth is not configured",
        )
    if not payload.id_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google id_token is required to link account",
        )

    user_info = await GoogleOAuthService.verify_id_token(payload.id_token)
    sub = user_info["sub"]
    is_verified = user_info["email_verified"]

    if not is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account email is not verified. Cannot link account.",
        )

    # Check if this google_sub is already linked to another account
    result = await db.execute(select(User).where(User.google_sub == sub))
    existing_linked = result.scalar_one_or_none()
    if existing_linked and existing_linked.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This Google account is already linked to another user profile.",
        )

    require_linkable(current_user, user_info["email"])
    current_user.google_sub = sub
    await db.commit()
    await db.refresh(current_user)
    return UserResponse.model_validate(current_user)


@router.get("/google/callback")
async def google_callback(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Handles Google OAuth callback, verifies email, links account, and sets session."""
    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth is not configured",
        )

    user_info = await GoogleOAuthService.extract_user_info(request)
    sub = user_info["sub"]
    email = user_info["email"]
    is_verified = user_info["email_verified"]
    name = user_info["name"]

    if not is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account email is not verified. Cannot link or create account.",
        )

    # Check if a user is currently logged in (linking from Settings via OAuth redirect)
    logged_in_user = await get_optional_user(request=request, db=db)
    if logged_in_user:
        result = await db.execute(select(User).where(User.google_sub == sub))
        existing_linked = result.scalar_one_or_none()
        if existing_linked and existing_linked.id != logged_in_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This Google account is already linked to another user profile.",
            )
        require_linkable(logged_in_user, email)
        logged_in_user.google_sub = sub
        if logged_in_user.email_verified_at is None and logged_in_user.email == email:
            logged_in_user.email_verified_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(logged_in_user)
        user = logged_in_user
    else:
        # 1. Check if user already linked with this google_sub
        result = await db.execute(select(User).where(User.google_sub == sub))
        user = result.scalar_one_or_none()

        if not user:
            # 2. Check if user exists by verified email
            result = await db.execute(select(User).where(User.email == email))
            existing_user = result.scalar_one_or_none()
            if existing_user:
                # If existing user has a password, do NOT auto-link. Tell them to sign in first.
                if existing_user.password_hash is not None:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            "An account with this email already exists. "
                            "Please sign in with your password and connect Google from Settings."
                        ),
                    )
                # If no password (OAuth-only account), link safely
                existing_user.google_sub = sub
                if existing_user.email_verified_at is None:
                    existing_user.email_verified_at = datetime.now(UTC)
                await db.commit()
                await db.refresh(existing_user)
                user = existing_user
            else:
                # Create new user
                user = User(
                    email=email,
                    password_hash=None,
                    google_sub=sub,
                    display_name=name,
                    show_mature=False,
                    taste_profile=None,
                    email_verified_at=datetime.now(UTC),
                )
                db.add(user)
                await db.commit()
                await db.refresh(user)

    # If request is from an API client expecting JSON, return UserResponse
    accept_header = request.headers.get("accept", "")
    if "application/json" in accept_header:
        res = JSONResponse(
            content=UserResponse.model_validate(user).model_dump(mode="json")
        )
        set_auth_cookies(res, user.id, user.email, user.session_version)
        return res

    # Otherwise redirect to frontend fixed URL from config (not request input)
    redirect_res = RedirectResponse(
        url=f"{settings.FRONTEND_URL}/", status_code=status.HTTP_302_FOUND
    )
    set_auth_cookies(redirect_res, user.id, user.email, user.session_version)
    return redirect_res
