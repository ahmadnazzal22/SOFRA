from __future__ import annotations

import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_admin_user,
    get_auth_settings,
    get_client_ip,
    get_current_user,
    get_current_user_for_password_change,
    get_optional_session,
)
from app.core.auth_settings import AuthSettings
from app.db.session import get_db
from app.models.authentication import GoogleNonce
from app.models.identity import User
from app.schemas.auth import (
    AcceptInvitationRequest,
    AdminMfaEnrollmentRequestBody,
    AdminMfaEnrollmentResponse,
    AdminMfaReplacementActivationRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    GoogleLoginRequest,
    GoogleNonceResponse,
    InvitationOtpRequest,
    LoginRequest,
    LogoutRequest,
    MeProfileUpdateRequest,
    MfaChallengeResponse,
    MfaLoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResendOtpRequest,
    ResetPasswordRequest,
    StaffLoginRequest,
    TestOtpRetrieveRequest,
    TestOtpRetrieveResponse,
    TokenResponse,
    UserResponse,
    VerifyPhoneRequest,
)
from app.schemas.google_oauth import (
    GoogleConfigResponse,
    GoogleExchangeRequest,
    GoogleLinkedResponse,
    GoogleLinkRequest,
    GoogleLinkRequiredResponse,
    GoogleRegisterRequest,
)
from app.services.admin_username_login import (
    AdminUsernameLoginRejected,
    login_admin_by_username,
)
from app.services.audit import record_event
from app.services.auth import (
    AuthenticationRejected,
    OtpRequest,
    TokenPair,
    login,
    login_with_username,
    mark_otp_channel,
    refresh,
    register_customer,
    request_otp,
    reset_password,
    verify_admin_mfa,
    verify_phone,
)
from app.services.google_accounts import (
    GoogleAccountUnavailable as GoogleLoginAccountUnavailable,
)
from app.services.google_accounts import (
    GoogleEmailNotLinked as GoogleLoginEmailNotLinked,
)
from app.services.google_accounts import (
    GoogleIdentityConflict as GoogleLoginIdentityConflict,
)
from app.services.google_accounts import (
    authenticate_google_identity,
)
from app.services.google_auth import (
    GoogleTokenInvalid,
    GoogleTokenVerifier,
    verify_google_id_token,
)
from app.services.google_oauth import (
    GoogleAccountNotLinked,
    GoogleAccountUnavailable,
    GoogleOAuthError,
    GoogleOAuthNotConfigured,
    GoogleOAuthSettings,
    create_link_ticket,
    exchange_code_for_identity,
    link_identity,
    read_link_ticket,
    sign_in_with_identity,
)
from app.services.invitations import (
    InvitationRejected,
    accept_invitation,
    request_invitation_otp,
)
from app.services.login_rate_limit import (
    GENERIC_RATE_LIMIT_MESSAGE,
    LoginRateLimited,
)
from app.services.mfa_auth import (
    MfaConfigurationError,
    MfaLoginRateLimited,
)
from app.services.mfa_enrollment import (
    MfaEnrollmentRejected,
    activate_admin_mfa_replacement,
    decide_admin_mfa_enrollment,
    request_admin_mfa_enrollment,
)
from app.services.otp import (
    InvalidOtp,
    OtpDeliveryError,
    OtpDispatcher,
    OtpRateLimited,
    TestOtpProvider,
    default_otp_dispatcher,
)
from app.services.otp_providers import generate_message_id
from app.services.otp_reconciliation import record_delivery_result
from app.services.password import hash_password, verify_password
from app.services.phone import InvalidPhoneNumber, normalize_phone
from app.services.sessions import (
    revoke_all_sessions,
    revoke_session,
    revoke_session_by_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["authentication"])


def get_otp_dispatcher() -> OtpDispatcher:
    return default_otp_dispatcher()


def _send_otp(
    session: Session,
    request_result,
    dispatcher: OtpDispatcher,
) -> None:
    if request_result.record is None or request_result.code is None:
        return
    record_id = request_result.record.id
    # Delivery is attempted *before* committing. ``issue_otp`` already consumed
    # any previous code and counted this send in the open transaction, so a
    # failure can simply roll the transaction back: the previously delivered
    # code stays valid, the send quota is not burned, and no unsent code is
    # ever persisted. (Committing first is what let a 202 hide a failed send.)
    try:
        result = dispatcher.send(
            request_result.record.phone_e164,
            request_result.code,
            message_id=generate_message_id(),
        )
    except OtpDeliveryError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="We could not send the verification code. Please try again.",
        ) from exc
    try:
        mark_otp_channel(session, record_id, result.channel)
        record_delivery_result(session, record_id, result)
        session.commit()
    except Exception:
        # The provider accepted the message but the record could not be stored.
        # Never report success for a code the customer cannot verify.
        session.rollback()
        raise


def _token_response(pair: TokenPair, requires_password_change: bool = False) -> TokenResponse:
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        session_id=pair.session_id,
        requires_password_change=requires_password_change,
    )


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        phone_e164=user.phone_e164,
        status=user.status,
        phone_verified_at=user.phone_verified_at,
        full_name=user.full_name,
        profile_completed=user.profile_completed,
        email=user.email,
        email_verified_at=user.email_verified_at,
        global_role=user.global_role.key if user.global_role else None,
        username=getattr(user, "username", None),
    )


@router.post("/register", status_code=status.HTTP_202_ACCEPTED)
def register(
    body: RegisterRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    dispatcher: OtpDispatcher = Depends(get_otp_dispatcher),
) -> dict[str, str]:
    try:
        request_result = register_customer(session, body.phone, body.password, settings)
    except OtpRateLimited as exc:
        # Re-registering within the 60s send window used to escape as a 500.
        raise HTTPException(
            status_code=429, detail=GENERIC_RATE_LIMIT_MESSAGE
        ) from exc
    except InvalidPhoneNumber as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "phone"],
                    "msg": "Phone number must be a valid international "
                    "E.164 number.",
                }
            ],
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "password"],
                    "msg": "Password must be at least 12 characters long.",
                }
            ],
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration is not available in this environment.",
        ) from exc
    _send_otp(session, request_result, dispatcher)
    return {"detail": "If registration is available, a verification code was sent."}


@router.post("/verify-phone")
def verify_phone_route(
    body: VerifyPhoneRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> UserResponse:
    try:
        user = verify_phone(session, body.phone, body.code, settings)
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except (AuthenticationRejected, InvalidOtp, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="Phone verification failed."
        ) from exc
    return _user_response(user)


@router.post("/resend-otp", status_code=status.HTTP_202_ACCEPTED)
def resend_otp(
    body: ResendOtpRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    dispatcher: OtpDispatcher = Depends(get_otp_dispatcher),
) -> dict[str, str]:
    try:
        request_result = request_otp(session, body.phone, body.purpose, settings)
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid request.") from exc
    _send_otp(session, request_result, dispatcher)
    return {"detail": "If eligible, a verification code was sent."}


@router.post("/test/otp", response_model=TestOtpRetrieveResponse, include_in_schema=False)
def retrieve_test_otp(
    body: TestOtpRetrieveRequest,
    request: Request,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TestOtpRetrieveResponse:
    """Retrieve a test OTP code (test deployment only).

    Only available when SOFRA_ENVIRONMENT=test with verified Neon project/branch/database.
    Requires the SOFRA_TEST_OTP_API_KEY environment variable to be set and provided
    via the X-Test-API-Key header.
    """
    # Verify test environment
    if not TestOtpProvider._is_test_environment():
        raise HTTPException(status_code=404, detail="Not found")

    # Verify test API key
    test_api_key = os.getenv("SOFRA_TEST_OTP_API_KEY")
    if not test_api_key:
        raise HTTPException(status_code=503, detail="Test OTP retrieval not configured")

    provided_key = request.headers.get("X-Test-API-Key")
    if not provided_key or provided_key != test_api_key:
        raise HTTPException(status_code=401, detail="Invalid test API key")

    try:
        phone_e164 = normalize_phone(body.phone)
    except InvalidPhoneNumber as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "phone"],
                    "msg": "Phone number must be a valid international "
                    "E.164 number.",
                }
            ],
        ) from exc
    entry = TestOtpProvider.retrieve_otp(
        session,
        phone_e164,
        body.purpose,
        encryption_key=settings.otp_encryption_key,
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="No valid OTP found for this phone and purpose")
    session.flush()

    code, expires_at = entry
    return TestOtpRetrieveResponse(
        code=code,
        expires_at=expires_at,
        phone_e164=phone_e164,
        purpose=body.purpose,
    )


@router.post("/login", response_model=TokenResponse | MfaChallengeResponse)
def login_route(
    body: LoginRequest,
    request: Request,
    session: Session = Depends(get_db),
    auth_settings: AuthSettings = Depends(get_auth_settings),
    client_ip: str = Depends(get_client_ip),
) -> TokenResponse | MfaChallengeResponse:
    try:
        result = login(
            session,
            body.phone,
            body.password,
            auth_settings,
            client_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        if result.pair is not None:
            return _token_response(result.pair, result.requires_password_change)
        return MfaChallengeResponse(
            challenge_token=result.challenge.token,
            expires_in=result.challenge.expires_in,
            requires_password_change=result.requires_password_change,
        )
    except MfaLoginRateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail="MFA verification is temporarily unavailable.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except LoginRateLimited as exc:
        # Identical response for known and unknown phone numbers, so throttling
        # never reveals whether an account exists.
        raise HTTPException(
            status_code=429,
            detail=GENERIC_RATE_LIMIT_MESSAGE,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=401, detail="Invalid phone number or password."
        ) from exc



@router.post("/courier/login", response_model=TokenResponse)
def courier_login_route(
    body: StaffLoginRequest,
    request: Request,
    session: Session = Depends(get_db),
    auth_settings: AuthSettings = Depends(get_auth_settings),
    client_ip: str = Depends(get_client_ip),
) -> TokenResponse:
    try:
        result = login_with_username(
            session,
            body.username,
            body.password,
            auth_settings,
            client_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
    except LoginRateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail=GENERIC_RATE_LIMIT_MESSAGE,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid username or password.") from exc
    return _token_response(result.pair, requires_password_change=result.requires_password_change)


@router.post("/admin/login", response_model=TokenResponse | MfaChallengeResponse)
def admin_login_route(
    body: StaffLoginRequest,
    request: Request,
    session: Session = Depends(get_db),
    auth_settings: AuthSettings = Depends(get_auth_settings),
    client_ip: str = Depends(get_client_ip),
) -> TokenResponse | MfaChallengeResponse:
    """SOFRA administrative username login.

    This is the supported administrative username path requested for this
    project. It reuses the same password hashing, session and token machinery
    as the rest of the platform. It does not weaken password security, it does
    not disable MFA, and it does not change the database schema. Administrative
    MFA remains required for the administrative phone login path.

    MFA enrollment is mandatory on this path: with MFA enrolled, this path
    returns an MFA challenge that must be verified before any session becomes
    usable. Without an enrolled credential the login is rejected (401) and no
    session or token is ever issued.
    """
    try:
        result = login_admin_by_username(
            session,
            body.username,
            body.password,
            auth_settings,
            client_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
    except LoginRateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail=GENERIC_RATE_LIMIT_MESSAGE,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except AdminUsernameLoginRejected as exc:
        detail = str(exc)
        if "MFA is not enrolled" in detail:
            raise HTTPException(
                status_code=401,
                detail="Administrative MFA is not enrolled. Please enroll MFA first.",
            ) from exc
        raise HTTPException(status_code=401, detail="Invalid username or password.") from exc
    if result.pair is not None:
        return _token_response(result.pair, requires_password_change=result.requires_password_change)
    return MfaChallengeResponse(
        challenge_token=result.challenge.token,
        expires_in=result.challenge.expires_in,
        requires_password_change=result.requires_password_change,
    )


@router.post("/change-password", response_model=dict[str, str])
def change_password(
    body: ChangePasswordRequest,
    user: User = Depends(get_current_user_for_password_change),
    session: Session = Depends(get_db),
) -> dict[str, str]:
    """Change the password for the authenticated user.

    Requires ``password_change_required=True`` on the account. Verifies the
    current password, hashes and stores the new one, then clears the flag so
    the account can be used normally. Password is never stored or logged in
    plain text.
    """
    if not user.password_change_required:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change is not required for this account.",
        )
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    try:
        user.password_hash = hash_password(body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user.password_change_required = False
    session.commit()
    record_event(
        session,
        "auth.password_changed",
        subject_user_id=user.id,
        actor_user_id=user.id,
        details={"method": "first_login_change"},
    )
    return {"detail": "Password changed successfully."}


@router.post("/mfa/verify", response_model=TokenResponse)
def verify_mfa_login_route(
    body: MfaLoginRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenResponse:
    from app.services.mfa_auth import (
        MfaConfigurationError,
        MfaLoginRejected,
    )

    try:
        result = verify_admin_mfa(session, body.challenge_token, body.code, settings)
        return _token_response(result.pair, requires_password_change=result.requires_password_change)
    except MfaLoginRateLimited as exc:
        raise HTTPException(
            status_code=429,
            detail="MFA verification is temporarily unavailable.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except MfaConfigurationError as exc:
        raise HTTPException(
            status_code=503, detail="Administrative MFA is not configured."
        ) from exc
    except MfaLoginRejected as exc:
        raise HTTPException(status_code=401, detail="MFA verification failed.") from exc


@router.post(
    "/mfa/enrollment-requests",
    response_model=AdminMfaEnrollmentResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_mfa_enrollment_route(
    body: AdminMfaEnrollmentRequestBody,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> AdminMfaEnrollmentResponse:
    try:
        setup = request_admin_mfa_enrollment(
            session,
            body.target_user_id,
            admin.id,
            settings,
            replaces_existing=body.replaces_existing,
        )
    except MfaConfigurationError as exc:
        raise HTTPException(
            status_code=503, detail="Administrative MFA is not configured."
        ) from exc
    except MfaEnrollmentRejected as exc:
        raise HTTPException(
            status_code=409, detail="MFA enrollment is unavailable."
        ) from exc
    return AdminMfaEnrollmentResponse(
        request_id=setup.request_id,
        provisioning_uri=setup.provisioning_uri,
        expires_at=setup.expires_at,
    )


def _decide_mfa_enrollment_route(
    request_id: uuid.UUID,
    admin: User,
    session: Session,
    *,
    approve: bool,
) -> dict[str, bool]:
    try:
        decide_admin_mfa_enrollment(session, request_id, admin.id, approve=approve)
    except MfaEnrollmentRejected as exc:
        raise HTTPException(
            status_code=409, detail="MFA enrollment decision is unavailable."
        ) from exc
    return {"approved" if approve else "rejected": True}


@router.post("/mfa/enrollment-requests/{request_id}/approve")
def approve_mfa_enrollment_route(
    request_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    return _decide_mfa_enrollment_route(request_id, admin, session, approve=True)


@router.post("/mfa/enrollment-requests/{request_id}/reject")
def reject_mfa_enrollment_route(
    request_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    return _decide_mfa_enrollment_route(request_id, admin, session, approve=False)


@router.post(
    "/mfa/enrollment-requests/{request_id}/activate-replacement",
    response_model=TokenResponse,
)
def activate_mfa_replacement_route(
    request_id: uuid.UUID,
    body: AdminMfaReplacementActivationRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenResponse:
    try:
        result = activate_admin_mfa_replacement(
            session, request_id, admin, body.code, settings
        )
    except MfaConfigurationError as exc:
        raise HTTPException(
            status_code=503, detail="Administrative MFA is not configured."
        ) from exc
    except MfaEnrollmentRejected as exc:
        raise HTTPException(
            status_code=400, detail="MFA replacement verification failed."
        ) from exc
    return _token_response(
        TokenPair(
            result.access_token,
            result.refresh_token,
            result.expires_at,
            result.session_id,
        )
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_route(
    body: RefreshRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    client_ip: str = Depends(get_client_ip),
) -> TokenResponse:
    from app.services.refresh import (
        RefreshRejected,
        RefreshReuseDetected,
        RefreshTokenUnknown,
    )
    from app.services.refresh_rate_limit import (
        GENERIC_REFRESH_RATE_LIMIT_MESSAGE,
        RefreshRateLimited,
        enforce_invalid_attempt_ip_limit,
        is_well_formed_token,
        record_invalid_attempt,
    )

    try:
        enforce_invalid_attempt_ip_limit(session, client_ip=client_ip)
        # Count malformed values too; otherwise trivial shape variations bypass
        # the IP budget. The body schema caps input size before this route.
        if not is_well_formed_token(body.refresh_token):
            record_invalid_attempt(session, client_ip=client_ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh session is unavailable.",
            )
        return _token_response(refresh(session, body.refresh_token, settings))
    except RefreshRateLimited as exc:
        # Rate limiting never revokes the session; revocation stays tied to
        # reuse detection only.
        raise HTTPException(
            status_code=429,
            detail=GENERIC_REFRESH_RATE_LIMIT_MESSAGE,
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    except RefreshReuseDetected:
        raise HTTPException(
            status_code=401, detail="Refresh session is unavailable."
        ) from None
    except RefreshTokenUnknown:
        # Persist only a generic reason and client IP, never the raw token.
        record_invalid_attempt(session, client_ip=client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session is unavailable.",
        ) from None
    except RefreshRejected as exc:
        raise HTTPException(
            status_code=401, detail="Refresh session is unavailable."
        ) from exc


@router.post("/logout")
def logout(
    body: LogoutRequest | None = None,
    context: tuple[User, uuid.UUID] | None = Depends(get_optional_session),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    """Revoke the current session.

    Two supported credentials:
    * a valid access token (existing behaviour), or
    * the session's refresh token in the body, which keeps logout available
      after the 120-second access token has expired (M11-4).
    """
    if body is not None and body.refresh_token:
        return {
            "logged_out": revoke_session_by_refresh_token(
                session, body.refresh_token, "logout"
            )
        }
    if context is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user, session_id = context
    return {"logged_out": revoke_session(session, session_id, "logout", user.id)}


@router.post("/logout-all")
def logout_all(
    user: User = Depends(get_current_user), session: Session = Depends(get_db)
) -> dict[str, int]:
    return {"revoked_sessions": revoke_all_sessions(session, user.id, "logout_all")}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    body: ForgotPasswordRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    dispatcher: OtpDispatcher = Depends(get_otp_dispatcher),
) -> dict[str, str]:
    try:
        request_result = request_otp(session, body.phone, "password_reset", settings)
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid request.") from exc
    _send_otp(session, request_result, dispatcher)
    return {"detail": "If the account is eligible, a reset code was sent."}


@router.post("/reset-password")
def reset_password_route(
    body: ResetPasswordRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> dict[str, str]:
    try:
        reset_password(
            session,
            body.phone,
            body.code,
            body.new_password,
            settings,
        )
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except (AuthenticationRejected, InvalidOtp, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Password reset failed.") from exc
    return {"detail": "Password reset successfully."}


@router.post("/invitations/otp", status_code=status.HTTP_202_ACCEPTED)
def request_invitation_otp_route(
    body: InvitationOtpRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    dispatcher: OtpDispatcher = Depends(get_otp_dispatcher),
) -> dict[str, str]:
    try:
        record, code = request_invitation_otp(
            session,
            token=body.token,
            phone=body.phone,
            settings=settings,
        )
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except (InvitationRejected, InvalidOtp, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="Invitation is invalid or unavailable."
        ) from exc
    _send_otp(session, OtpRequest(record=record, code=code), dispatcher)
    return {"detail": "If the invitation is available, a verification code was sent."}


@router.post("/invitations/accept")
def accept_invitation_route(
    body: AcceptInvitationRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> dict[str, str]:
    try:
        user = accept_invitation(
            session,
            token=body.token,
            phone=body.phone,
            otp=body.code,
            password=body.password,
            settings=settings,
        )
    except OtpRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except (InvitationRejected, InvalidOtp, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="Invitation is invalid or unavailable."
        ) from exc
    return {"user_id": str(user.id), "status": "accepted"}


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> UserResponse:
    return _user_response(user)


@router.patch("/me/profile", response_model=UserResponse)
def update_me_profile(
    body: MeProfileUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> UserResponse:
    """Set the customer's chosen display name and close the onboarding step."""
    full_name = (body.full_name or "").strip()
    if not full_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A display name is required to continue.",
        )
    user.full_name = full_name
    user.profile_completed = True
    session.commit()
    return _user_response(user)


# --------------------------------------------------------------- Google OAuth
# SOFRA accounts stay phone-first: Google only *links* a verified subject to an
# existing account. A new Google visitor receives a signed link ticket and must
# complete phone registration plus OTP, so no session can ever exist without a
# verified phone number.


def _google_settings_or_503() -> GoogleOAuthSettings:
    try:
        return GoogleOAuthSettings.from_environment()
    except GoogleOAuthNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured.",
        ) from exc


@router.get("/google/config", response_model=GoogleConfigResponse)
def google_config() -> GoogleConfigResponse:
    """Public discovery: is Google sign-in configured on this deployment?

    Only the public client id, the registered redirect URI and the scope list
    are returned. The client secret never leaves the server.
    """
    try:
        settings = GoogleOAuthSettings.from_environment()
    except GoogleOAuthNotConfigured:
        return GoogleConfigResponse(enabled=False)
    return GoogleConfigResponse(
        enabled=True,
        client_id=settings.client_id,
        redirect_uri=settings.redirect_uri,
        scopes=settings.scopes,
    )


@router.get("/google/nonce", response_model=GoogleNonceResponse)
def google_nonce_route(
    settings: AuthSettings = Depends(get_auth_settings),
    session: Session = Depends(get_db),
) -> GoogleNonceResponse:
    """Issue a server-bound, single-use nonce for Google ID Token binding."""
    if not settings.google_client_id:
        raise HTTPException(
            status_code=503, detail="Google sign-in is not configured."
        )
    nonce = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    session.add(GoogleNonce(nonce=nonce, expires_at=expires_at))
    session.flush()
    return GoogleNonceResponse(nonce=nonce)


@router.post("/google/exchange", response_model=TokenResponse)
def google_exchange(
    body: GoogleExchangeRequest,
    request: Request,
    session: Session = Depends(get_db),
    auth_settings: AuthSettings = Depends(get_auth_settings),
    client_ip: str = Depends(get_client_ip),
):
    """Exchange a BFF authorization code for a SOFRA session.

    The response is a token pair only when a verified Google subject is already
    linked to an active, phone-verified, non-administrative account. Otherwise a
    stable machine-readable code is returned and no session is created.
    """
    settings = _google_settings_or_503()
    try:
        identity = exchange_code_for_identity(
            settings,
            code=body.code,
            code_verifier=body.code_verifier,
            redirect_uri=body.redirect_uri,
            nonce=body.nonce,
        )
    except GoogleOAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google sign-in failed.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    del request
    try:
        pair = sign_in_with_identity(
            session,
            identity=identity,
            settings=auth_settings,
            client_ip=client_ip,
        )
    except GoogleAccountNotLinked:
        # No account exists for this subject yet. The ticket proves the subject
        # was verified by Google and expires in ten minutes; it grants nothing
        # on its own.
        ticket = create_link_ticket(identity, auth_settings)
        session.commit()
        body_409 = GoogleLinkRequiredResponse(link_ticket=ticket)
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=body_409.model_dump()
        )
    except GoogleAccountUnavailable as exc:
        session.commit()
        if exc.reason == "already_linked":
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "code": "google_account_already_linked",
                    "detail": "This Google account is already linked to another "
                    "SOFRA account.",
                },
            )
        code = (
            "google_admin_password_required"
            if exc.reason == "admin_requires_password_mfa"
            else "google_phone_verification_required"
        )
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "code": code,
                "detail": "This account must finish signing in with a phone "
                "number and password.",
            },
        )
    session.commit()
    return _token_response(pair)


@router.post("/google/register", status_code=status.HTTP_202_ACCEPTED)
def google_register(
    body: GoogleRegisterRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    dispatcher: OtpDispatcher = Depends(get_otp_dispatcher),
) -> dict[str, str]:
    """Create the phone account behind a verified Google identity.

    Reuses the normal phone registration path: the account starts ``pending``,
    its phone must be verified with an OTP, and only then can Google sign-in
    produce a session. A phone that already exists is never silently attached to
    a new Google subject, and the answer is identical either way.
    """
    try:
        identity = read_link_ticket(body.link_ticket, settings)
    except GoogleOAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google sign-up could not be completed.",
        ) from exc
    try:
        request_result = register_customer(session, body.phone, body.password, settings)
    except OtpRateLimited as exc:
        raise HTTPException(
            status_code=429, detail=GENERIC_RATE_LIMIT_MESSAGE
        ) from exc
    except InvalidPhoneNumber as exc:
        raise HTTPException(
            status_code=422, detail="Phone number must be a valid E.164 number."
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Password must be at least 12 characters long."
        ) from exc
    if request_result.record is not None and request_result.record.user_id:
        user = session.get(User, request_result.record.user_id)
        if user is not None:
            try:
                link_identity(session, user=user, identity=identity)
            except GoogleAccountUnavailable:
                # A concurrent link is not an error the caller can act on, and
                # the account itself is still usable through phone sign-in.
                pass
    _send_otp(session, request_result, dispatcher)
    return {"detail": "If registration is available, a verification code was sent."}


@router.post("/google/link", response_model=GoogleLinkedResponse)
def google_link(
    body: GoogleLinkRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> GoogleLinkedResponse:
    """Link a verified Google identity to the signed-in account."""
    try:
        identity = read_link_ticket(body.link_ticket, settings)
    except GoogleOAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google account linking failed.",
        ) from exc
    try:
        row = link_identity(session, user=user, identity=identity)
    except GoogleAccountUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Google account cannot be linked to this user.",
        ) from exc
    session.commit()
    return GoogleLinkedResponse(email=row.email)


# ------------------------------------------------- Google standalone sign-in
# The Next.js BFF performs the browser handshake and code exchange; this route
# only accepts the resulting verified ID token. A first-time verified email
# registers a phone-less customer, so Google sign-in is an independent channel
# alongside the existing phone-first linking routes above.


def get_google_token_verifier() -> GoogleTokenVerifier:
    return verify_google_id_token


@router.post("/google", response_model=TokenResponse)
def google_login_route(
    body: GoogleLoginRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    verifier: GoogleTokenVerifier = Depends(get_google_token_verifier),
) -> TokenResponse:
    """Exchange a BFF-verified Google code flow result for a SOFRA session."""
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured.",
        )
    # Atomically consume the issued nonce: lock the row, verify it is
    # unconsumed and unexpired, then mark it consumed. The partial unique
    # index on (nonce) WHERE consumed_at IS NULL prevents duplicate
    # unconsumed rows; FOR UPDATE serializes concurrent consumers so exactly
    # one can succeed.
    nonce_row = session.execute(
        select(GoogleNonce).where(
            GoogleNonce.nonce == body.nonce,
            GoogleNonce.consumed_at.is_(None),
            GoogleNonce.expires_at > func.now(),
        ).with_for_update()
    ).scalar_one_or_none()
    if nonce_row is None:
        raise HTTPException(
            status_code=401, detail="Google sign-in failed."
        )
    nonce_row.consumed_at = func.now()
    session.flush()

    try:
        claims = verifier(body.id_token, body.nonce, settings.google_client_id)
    except GoogleTokenInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google sign-in failed.",
        ) from exc

    try:
        pair = authenticate_google_identity(session, claims, settings)
    except GoogleLoginEmailNotLinked as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google email is not linked to a SOFRA account.",
        ) from exc
    except GoogleLoginIdentityConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Google identity is already linked.",
        ) from exc
    except GoogleLoginAccountUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is unavailable.",
        ) from exc
    return _token_response(pair)
