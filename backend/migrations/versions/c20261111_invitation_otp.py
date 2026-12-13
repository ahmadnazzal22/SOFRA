"""Allow OTP purpose for accepting account invitations."""

import sqlalchemy as sa
from alembic import context, op

revision = "c20261111invotp"
down_revision = "c20261110auth"
branch_labels = None
depends_on = None


_OLD_PURPOSES = "purpose IN ('registration', 'password_reset', 'phone_change')"
_NEW_PURPOSES = (
    "purpose IN ('registration', 'password_reset', 'phone_change', "
    "'invitation_acceptance')"
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_phone_verification_codes_purpose",
        "phone_verification_codes",
        type_="check",
    )
    op.create_check_constraint(
        "ck_phone_verification_codes_purpose",
        "phone_verification_codes",
        _NEW_PURPOSES,
    )
    op.drop_constraint(
        "ck_phone_verification_limits_purpose",
        "phone_verification_limits",
        type_="check",
    )
    op.create_check_constraint(
        "ck_phone_verification_limits_purpose",
        "phone_verification_limits",
        _NEW_PURPOSES,
    )


def downgrade() -> None:
    used = False
    if not context.is_offline_mode():
        used = op.get_bind().scalar(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM phone_verification_codes "
                "WHERE purpose = 'invitation_acceptance') OR EXISTS "
                "(SELECT 1 FROM phone_verification_limits "
                "WHERE purpose = 'invitation_acceptance')"
            )
        )
    if used:
        raise RuntimeError(
            "Cannot downgrade while invitation-acceptance OTP state exists."
        )
    op.drop_constraint(
        "ck_phone_verification_codes_purpose",
        "phone_verification_codes",
        type_="check",
    )
    op.create_check_constraint(
        "ck_phone_verification_codes_purpose",
        "phone_verification_codes",
        _OLD_PURPOSES,
    )
    op.drop_constraint(
        "ck_phone_verification_limits_purpose",
        "phone_verification_limits",
        type_="check",
    )
    op.create_check_constraint(
        "ck_phone_verification_limits_purpose",
        "phone_verification_limits",
        _OLD_PURPOSES,
    )
