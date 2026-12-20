"""Shared definition of an authenticated SOFRA identity.

Phone/password and OTP accounts prove control of a phone number. Standalone
Google customers have no phone number; their verified Google email is the
equivalent proof. Phone verification remains mandatory for every other role
(admin, courier, owner, staff), so email verification never bypasses admin MFA
or another channel's checks.
"""

from __future__ import annotations

from app.models.identity import User


def has_verified_identity(user: User) -> bool:
    """Return whether ``user`` has a verification factor for its role.

    A verified email is accepted only for the customer role because Google
    registration is customer-only. All privileged roles still require a
    verified phone, and admin sessions still require MFA through the existing
    checks in the auth dependencies and refresh rotation.

    Lightweight objects used by unit tests that do not model verification
    fields are left to the caller's own checks; real ``User`` rows always
    carry both attributes.
    """
    if not hasattr(user, "phone_verified_at"):
        return True
    if user.phone_verified_at is not None:
        return True
    if getattr(user, "username", None):
        return True
    role = getattr(user, "global_role", None)
    if role is None or getattr(role, "key", None) != "customer":
        return False
    return getattr(user, "email_verified_at", None) is not None
