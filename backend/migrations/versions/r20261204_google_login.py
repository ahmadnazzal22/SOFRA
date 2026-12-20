"""Add standalone Google customer sign-in.

The verified Google flow registers a phone-less customer with a verified
email, so ``users`` gains nullable email columns and a unique email index while
``phone_e164`` becomes nullable. ``google_identities`` stores the stable Google
``sub`` claim.

This migration is rebased onto SOFRA's current OAuth branch head
(``q20261204oauthidentities``) rather than the detached verification tree. The
statements are idempotent so a database that already carries part of this
schema can still be upgraded safely.
"""

from __future__ import annotations

from alembic import op

revision = "r20261204googlelogin"
down_revision = "q20261204oauthidentities"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(320)")
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at "
        "TIMESTAMP WITH TIME ZONE"
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_users_email_lowercase'
            ) THEN
                ALTER TABLE users ADD CONSTRAINT ck_users_email_lowercase
                CHECK (email IS NULL OR email = lower(email));
            END IF;
        END $$;
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email ON users (email)"
    )

    # A standalone Google customer has no phone. PostgreSQL permits many NULLs
    # in a unique column, so real phone numbers stay unique.
    op.execute("ALTER TABLE users ALTER COLUMN phone_e164 DROP NOT NULL")
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_phone_e164")
    op.execute(
        """
        ALTER TABLE users ADD CONSTRAINT ck_users_phone_e164
        CHECK (phone_e164 IS NULL OR phone_e164 ~ '^[+][1-9][0-9]{7,14}$')
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_users_has_identity'
            ) THEN
                ALTER TABLE users ADD CONSTRAINT ck_users_has_identity
                CHECK (phone_e164 IS NOT NULL OR email IS NOT NULL);
            END IF;
        END $$;
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS google_identities (
            user_id UUID NOT NULL,
            subject VARCHAR(255) NOT NULL,
            email VARCHAR(320) NOT NULL,
            linked_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            last_authenticated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT google_identities_pkey PRIMARY KEY (user_id),
            CONSTRAINT ck_google_identities_subject CHECK (length(subject) > 0),
            CONSTRAINT ck_google_identities_email_lowercase
                CHECK (email IS NOT NULL AND email = lower(email)),
            CONSTRAINT uq_google_identities_subject UNIQUE (subject),
            CONSTRAINT google_identities_user_id_fkey
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_google_identities_email "
        "ON google_identities (email)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_google_identities_email")
    op.execute("DROP TABLE IF EXISTS google_identities")
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_has_identity")
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_phone_e164")
    # Only restore NOT NULL when no phone-less rows were created.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM users WHERE phone_e164 IS NULL) THEN
                ALTER TABLE users ALTER COLUMN phone_e164 SET NOT NULL;
            END IF;
        END $$;
        """
    )
    op.execute(
        """
        ALTER TABLE users ADD CONSTRAINT ck_users_phone_e164
        CHECK (phone_e164 ~ '^[+][1-9][0-9]{7,14}$')
        """
    )
    op.execute("DROP INDEX IF EXISTS uq_users_email")
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_email_lowercase")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS email_verified_at")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS email")
