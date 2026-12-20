from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_auth_settings, get_current_session_id, get_current_user
from app.core.auth_settings import AuthSettings
from app.db.session import get_db
from app.models.identity import User
from app.schemas.auth import (
    AcceptInvitationRequest,
    ForgotPasswordRequest,
    InvitationOtpRequest,
    LoginRequest,
    MfaVerifyRequest,
    ProvisionAdminRequest,
    ProvisionAdminResponse,
    RefreshRequest,
    RegisterRequest,
    ResendOtpRequest,
    ResetPasswordRequest,
    StaffLoginRequest,
    StaffLoginResponse,
    TokenResponse,
    UserResponse,
    VerifyPhoneRequest,
)
from app.services.auth import (
    AuthenticationRejected,
    OtpRequest,
    TokenPair,
    create_initial_admin,
    login,
    login_staff,
    mark_otp_channel,
    refresh,
    register_customer,
    request_otp,
    reset_password,
    verify_phone,
    verify_staff_mfa,
)
from app.services.invitations import (
    InvitationRejected,
    accept_invitation,
    request_invitation_otp,
)
from app.services.mfa import InvalidMfaToken, MfaRateLimited
from app.services.otp import (
    InvalidOtp,
    OtpDeliveryError,
    OtpDispatcher,
    OtpRateLimited,
    consume_failed_delivery,
    default_otp_dispatcher,
)
from app.services.sessions import revoke_all_sessions, revoke_session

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
    session.commit()
    try:
        channel = dispatcher.send(request_result.record.phone_e164, request_result.code)
    except OtpDeliveryError as exc:
        consume_failed_delivery(session, record_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    mark_otp_channel(session, record_id, channel)
    session.commit()


def _token_response(pair: TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        session_id=pair.session_id,
    )


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        phone_e164=user.phone_e164,
        status=user.status,
        phone_verified_at=user.phone_verified_at,
        global_role=user.global_role.key if user.global_role else None,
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
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Invalid registration request."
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


@router.post("/login", response_model=TokenResponse)
def login_route(
    body: LoginRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenResponse:
    try:
        return _token_response(login(session, body.phone, body.password, settings))
    except ValueError as exc:
        raise HTTPException(
            status_code=401, detail="Invalid phone number or password."
        ) from exc


@router.post("/staff/login", response_model=StaffLoginResponse)
def staff_login_route(
    body: StaffLoginRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> StaffLoginResponse:
    try:
        result = login_staff(
            session, body.username, body.password, settings
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=401, detail="Invalid username or password."
        ) from exc
    if result.kind == "mfa_required":
        payload: dict[str, object] = {
            "kind": "mfa_required",
            "challenge_id": result.challenge_id,
        }
        if os.getenv("SOFRA_TESTING") == "1":
            payload["challenge_token"] = result.challenge_token
        return StaffLoginResponse(**payload)
    pair = result.pair
    assert pair is not None
    return StaffLoginResponse(
        kind="tokens",
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=120,
        session_id=pair.session_id,
    )


@router.post("/staff/mfa-verify", response_model=StaffLoginResponse)
def staff_mfa_verify_route(
    body: MfaVerifyRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> StaffLoginResponse:
    try:
        pair = verify_staff_mfa(session, body.challenge_id, body.token, settings)
    except MfaRateLimited as exc:
        raise HTTPException(status_code=429, detail="Please try again later.") from exc
    except (InvalidMfaToken, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail="MFA verification failed."
        ) from exc
    return StaffLoginResponse(
        kind="tokens",
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=120,
        session_id=pair.session_id,
    )


@router.post("/admin/provision", response_model=ProvisionAdminResponse, status_code=201)
def provision_initial_admin(
    body: ProvisionAdminRequest,
    session: Session = Depends(get_db),
) -> ProvisionAdminResponse:
    try:
        user = create_initial_admin(session, body.username, body.email, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ProvisionAdminResponse(
        id=user.id,
        username=user.username,
        status=user.status,
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_route(
    body: RefreshRequest,
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> TokenResponse:
    from app.services.refresh import RefreshRejected

    try:
        return _token_response(refresh(session, body.refresh_token, settings))
    except RefreshRejected as exc:
        raise HTTPException(
            status_code=401, detail="Refresh session is unavailable."
        ) from exc


@router.post("/logout")
def logout(
    user: User = Depends(get_current_user),
    session_id: uuid.UUID = Depends(get_current_session_id),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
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
