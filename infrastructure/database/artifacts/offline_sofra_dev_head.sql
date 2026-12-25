BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> c20261110auth

CREATE TABLE permissions (
    id UUID NOT NULL, 
    key VARCHAR(100) NOT NULL, 
    description VARCHAR(255), 
    is_active BOOLEAN DEFAULT 'true' NOT NULL, 
    PRIMARY KEY (id), 
    UNIQUE (key)
);

CREATE TABLE phone_verification_limits (
    phone_e164 VARCHAR(16) NOT NULL, 
    purpose VARCHAR(24) NOT NULL, 
    window_started_at TIMESTAMP WITH TIME ZONE, 
    sends_in_window INTEGER DEFAULT '0' NOT NULL, 
    next_send_at TIMESTAMP WITH TIME ZONE, 
    failed_attempts INTEGER DEFAULT '0' NOT NULL, 
    blocked_until TIMESTAMP WITH TIME ZONE, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (phone_e164, purpose), 
    CONSTRAINT ck_phone_verification_limits_phone_e164 CHECK (phone_e164 ~ '^[+][1-9][0-9]{7,14}$'), 
    CONSTRAINT ck_phone_verification_limits_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change')), 
    CONSTRAINT ck_phone_verification_limits_failed_attempts CHECK (failed_attempts >= 0), 
    CONSTRAINT ck_phone_verification_limits_send_count CHECK (sends_in_window BETWEEN 0 AND 3)
);

CREATE TABLE roles (
    id UUID NOT NULL, 
    key VARCHAR(32) NOT NULL, 
    name VARCHAR(80) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_roles_key CHECK (key IN ('customer', 'courier', 'admin')), 
    UNIQUE (key)
);

CREATE TABLE stores (
    id UUID NOT NULL, 
    name VARCHAR(160) NOT NULL, 
    is_active BOOLEAN DEFAULT 'true' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id)
);

CREATE TABLE store_roles (
    id UUID NOT NULL, 
    store_id UUID NOT NULL, 
    key VARCHAR(64) NOT NULL, 
    name VARCHAR(80) NOT NULL, 
    is_active BOOLEAN DEFAULT 'true' NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_store_roles_key CHECK (key IN ('owner', 'manager', 'order_staff', 'menu_staff')), 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
    CONSTRAINT uq_store_roles_store_id UNIQUE (store_id, id), 
    CONSTRAINT uq_store_roles_store_key UNIQUE (store_id, key)
);

CREATE TABLE users (
    id UUID NOT NULL, 
    phone_e164 VARCHAR(16) NOT NULL, 
    password_hash VARCHAR(512) NOT NULL, 
    role_id UUID, 
    status VARCHAR(16) DEFAULT 'pending' NOT NULL, 
    phone_verified_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_users_phone_e164 CHECK (phone_e164 ~ '^[+][1-9][0-9]{7,14}$'), 
    CONSTRAINT ck_users_status CHECK (status IN ('pending', 'active', 'suspended', 'disabled')), 
    CONSTRAINT ck_users_password_hash_not_empty CHECK (length(password_hash) > 0), 
    FOREIGN KEY(role_id) REFERENCES roles (id) ON DELETE RESTRICT, 
    UNIQUE (phone_e164)
);

CREATE TABLE account_invitations (
    id UUID NOT NULL, 
    phone_e164 VARCHAR(16) NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    invited_by_user_id UUID NOT NULL, 
    accepted_by_user_id UUID, 
    global_role_id UUID, 
    store_id UUID, 
    store_role_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE DEFAULT (CURRENT_TIMESTAMP + INTERVAL '72 hours') NOT NULL, 
    accepted_at TIMESTAMP WITH TIME ZONE, 
    cancelled_at TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_account_invitations_max_lifetime CHECK (expires_at <= created_at + INTERVAL '72 hours'), 
    CONSTRAINT ck_account_invitations_phone_e164 CHECK (phone_e164 ~ '^[+][1-9][0-9]{7,14}$'), 
    CONSTRAINT ck_account_invitations_target_role_kind CHECK ((store_id IS NULL) = (global_role_id IS NOT NULL)), 
    CONSTRAINT ck_account_invitations_target_role_pair CHECK ((store_id IS NULL) = (store_role_id IS NULL)), 
    CONSTRAINT ck_account_invitations_single_terminal_state CHECK (accepted_at IS NULL OR cancelled_at IS NULL), 
    CONSTRAINT ck_account_invitations_expires_after_creation CHECK (expires_at > created_at), 
    CONSTRAINT ck_account_invitations_token_hash_length CHECK (length(token_hash) = 64), 
    FOREIGN KEY(accepted_by_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    FOREIGN KEY(global_role_id) REFERENCES roles (id) ON DELETE RESTRICT, 
    FOREIGN KEY(invited_by_user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_account_invitations_store_role_scope FOREIGN KEY(store_id, store_role_id) REFERENCES store_roles (store_id, id) ON DELETE RESTRICT, 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
    UNIQUE (token_hash)
);

CREATE INDEX ix_account_invitations_phone_created ON account_invitations (phone_e164, created_at);

CREATE TABLE auth_audit_logs (
    id UUID NOT NULL, 
    actor_user_id UUID, 
    subject_user_id UUID, 
    event_type VARCHAR(100) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    details JSONB NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    FOREIGN KEY(subject_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_auth_audit_logs_actor_created ON auth_audit_logs (actor_user_id, created_at);

CREATE INDEX ix_auth_audit_logs_event_created ON auth_audit_logs (event_type, created_at);

CREATE INDEX ix_auth_audit_logs_subject_created ON auth_audit_logs (subject_user_id, created_at);

CREATE TABLE phone_verification_codes (
    id UUID NOT NULL, 
    user_id UUID, 
    phone_e164 VARCHAR(16) NOT NULL, 
    purpose VARCHAR(24) NOT NULL, 
    channel VARCHAR(16) NOT NULL, 
    code_hmac VARCHAR(64) NOT NULL, 
    attempt_count INTEGER DEFAULT '0' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE DEFAULT (CURRENT_TIMESTAMP + INTERVAL '2 minutes') NOT NULL, 
    consumed_at TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_phone_verification_codes_channel CHECK (channel IN ('whatsapp', 'sms')), 
    CONSTRAINT ck_phone_verification_codes_max_lifetime CHECK (expires_at <= created_at + INTERVAL '2 minutes'), 
    CONSTRAINT ck_phone_verification_codes_phone_e164 CHECK (phone_e164 ~ '^[+][1-9][0-9]{7,14}$'), 
    CONSTRAINT ck_phone_verification_codes_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change')), 
    CONSTRAINT ck_phone_verification_codes_attempt_count CHECK (attempt_count >= 0), 
    CONSTRAINT ck_phone_verification_codes_expires_after_creation CHECK (expires_at > created_at), 
    CONSTRAINT ck_phone_verification_codes_hmac_length CHECK (length(code_hmac) = 64), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_phone_verification_codes_phone_purpose_created ON phone_verification_codes (phone_e164, purpose, created_at);

CREATE UNIQUE INDEX uq_phone_verification_codes_unconsumed ON phone_verification_codes (phone_e164, purpose) WHERE consumed_at IS NULL;

CREATE TABLE refresh_sessions (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    revoke_reason VARCHAR(64), 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_refresh_sessions_active_user ON refresh_sessions (user_id) WHERE revoked_at IS NULL;

CREATE TABLE store_memberships (
    id UUID NOT NULL, 
    store_id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    store_role_id UUID NOT NULL, 
    status VARCHAR(16) DEFAULT 'active' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_store_memberships_status CHECK (status IN ('active', 'suspended', 'revoked')), 
    CONSTRAINT fk_store_memberships_store_role_scope FOREIGN KEY(store_id, store_role_id) REFERENCES store_roles (store_id, id) ON DELETE RESTRICT, 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    CONSTRAINT uq_store_memberships_store_user UNIQUE (store_id, user_id)
);

CREATE TABLE store_role_permissions (
    store_role_id UUID NOT NULL, 
    permission_id UUID NOT NULL, 
    PRIMARY KEY (store_role_id, permission_id), 
    FOREIGN KEY(permission_id) REFERENCES permissions (id) ON DELETE CASCADE, 
    FOREIGN KEY(store_role_id) REFERENCES store_roles (id) ON DELETE CASCADE
);

CREATE TABLE refresh_token_history (
    id UUID NOT NULL, 
    refresh_session_id UUID NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    issued_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    consumed_at TIMESTAMP WITH TIME ZONE, 
    replaced_by_token_hash VARCHAR(64), 
    PRIMARY KEY (id), 
    CONSTRAINT ck_refresh_token_history_rotation_pair CHECK ((consumed_at IS NULL) = (replaced_by_token_hash IS NULL)), 
    CONSTRAINT ck_refresh_token_history_consumed_after_issue CHECK (consumed_at IS NULL OR consumed_at >= issued_at), 
    CONSTRAINT ck_refresh_token_history_hash_length CHECK (length(token_hash) = 64), 
    CONSTRAINT fk_refresh_token_history_successor_same_session FOREIGN KEY(refresh_session_id, replaced_by_token_hash) REFERENCES refresh_token_history (refresh_session_id, token_hash) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED, 
    FOREIGN KEY(refresh_session_id) REFERENCES refresh_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT uq_refresh_token_history_successor UNIQUE (refresh_session_id, replaced_by_token_hash), 
    CONSTRAINT uq_refresh_token_history_session_hash UNIQUE (refresh_session_id, token_hash), 
    UNIQUE (token_hash)
);

CREATE INDEX ix_refresh_token_history_session_issued ON refresh_token_history (refresh_session_id, issued_at);

CREATE UNIQUE INDEX uq_refresh_token_history_current_per_session ON refresh_token_history (refresh_session_id) WHERE consumed_at IS NULL;

CREATE FUNCTION auth_reject_terminal_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'phone_verification_codes' THEN
        IF OLD.consumed_at IS NOT NULL THEN
            RAISE EXCEPTION 'consumed verification codes are immutable';
        END IF;
    ELSIF TG_TABLE_NAME = 'account_invitations' THEN
        IF OLD.accepted_at IS NOT NULL
           OR OLD.cancelled_at IS NOT NULL THEN
            RAISE EXCEPTION 'terminal invitations are immutable';
        END IF;
    ELSIF TG_TABLE_NAME = 'refresh_token_history' THEN
        IF OLD.consumed_at IS NOT NULL THEN
            RAISE EXCEPTION 'consumed refresh tokens are immutable';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;;

CREATE TRIGGER trg_phone_verification_code_immutable BEFORE UPDATE ON phone_verification_codes FOR EACH ROW EXECUTE FUNCTION auth_reject_terminal_update();

CREATE TRIGGER trg_account_invitation_immutable BEFORE UPDATE ON account_invitations FOR EACH ROW EXECUTE FUNCTION auth_reject_terminal_update();

CREATE TRIGGER trg_refresh_token_history_immutable BEFORE UPDATE ON refresh_token_history FOR EACH ROW EXECUTE FUNCTION auth_reject_terminal_update();

INSERT INTO alembic_version (version_num) VALUES ('c20261110auth') RETURNING alembic_version.version_num;

-- Running upgrade c20261110auth -> c20261111invotp

ALTER TABLE phone_verification_codes DROP CONSTRAINT ck_phone_verification_codes_purpose;

ALTER TABLE phone_verification_codes ADD CONSTRAINT ck_phone_verification_codes_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change', 'invitation_acceptance'));

ALTER TABLE phone_verification_limits DROP CONSTRAINT ck_phone_verification_limits_purpose;

ALTER TABLE phone_verification_limits ADD CONSTRAINT ck_phone_verification_limits_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change', 'invitation_acceptance'));

UPDATE alembic_version SET version_num='c20261111invotp' WHERE alembic_version.version_num = 'c20261110auth';

-- Running upgrade c20261111invotp -> d20261111catalog

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE brands (
    id UUID NOT NULL, 
    name VARCHAR(160) NOT NULL, 
    description TEXT, 
    logo_url VARCHAR(2048), 
    review_status VARCHAR(24) DEFAULT 'draft' NOT NULL, 
    is_active BOOLEAN DEFAULT false NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_brands_review_status CHECK (review_status IN ('draft', 'pending_review', 'approved', 'rejected'))
);

CREATE TABLE branches (
    id UUID NOT NULL, 
    brand_id UUID NOT NULL, 
    store_id UUID NOT NULL, 
    name VARCHAR(160) NOT NULL, 
    address VARCHAR(512), 
    timezone_name VARCHAR(64) NOT NULL, 
    location geometry(POINT,4326), 
    review_status VARCHAR(24) DEFAULT 'draft' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_branches_review_status CHECK (review_status IN ('draft', 'pending_review', 'approved', 'rejected')), 
    FOREIGN KEY(brand_id) REFERENCES brands (id) ON DELETE RESTRICT, 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_branches_store_id UNIQUE (store_id)
);

CREATE INDEX ix_branches_location_gist ON branches USING gist (location);

CREATE TABLE branch_opening_hours (
    id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    day_of_week INTEGER NOT NULL, 
    opens_at TIME WITHOUT TIME ZONE NOT NULL, 
    closes_at TIME WITHOUT TIME ZONE NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_branch_opening_hours_day CHECK (day_of_week BETWEEN 0 AND 6), 
    CONSTRAINT ck_branch_opening_hours_time_range CHECK (opens_at <> closes_at), 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_branch_opening_hours_interval UNIQUE (branch_id, day_of_week, opens_at)
);

CREATE TABLE menus (
    id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    description VARCHAR(512), 
    sort_order INTEGER DEFAULT '0' NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_menus_branch_name UNIQUE (branch_id, name)
);

CREATE TABLE categories (
    id UUID NOT NULL, 
    menu_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    description VARCHAR(512), 
    sort_order INTEGER DEFAULT '0' NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(menu_id) REFERENCES menus (id) ON DELETE RESTRICT
);

CREATE TABLE items (
    id UUID NOT NULL, 
    category_id UUID NOT NULL, 
    name VARCHAR(160) NOT NULL, 
    description TEXT, 
    image_url VARCHAR(2048), 
    sort_order INTEGER DEFAULT '0' NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(category_id) REFERENCES categories (id) ON DELETE RESTRICT
);

CREATE TABLE branch_items (
    id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    item_id UUID NOT NULL, 
    price NUMERIC(10, 3) NOT NULL, 
    currency VARCHAR(3) DEFAULT 'JOD' NOT NULL, 
    is_available BOOLEAN DEFAULT false NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_branch_items_price_positive CHECK (price > 0), 
    CONSTRAINT ck_branch_items_currency CHECK (currency ~ '^[A-Z]{3}$'), 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_branch_items_branch_item UNIQUE (branch_id, item_id)
);

INSERT INTO permissions (id, key, description, is_active) VALUES ('7a9df5fe-83d4-5568-a595-e1cb4daab433', 'orders.read', 'View store orders', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('7faaf3b0-af53-521f-8b49-307e007e495e', 'orders.manage', 'Create and update store orders', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('f2bf55c0-20bc-5988-908e-2ffc05654ff5', 'menu.read', 'View the store menu', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('fa9a7d4b-9744-532b-9177-5d6cd6a2a123', 'menu.manage', 'Create, update and remove menu items', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c7771581-a9af-5899-9371-65af30ec263d', 'store.profile.read', 'View store profile data', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('853c3ecc-df15-561b-aa8e-827183aaa994', 'store.profile.manage', 'Edit store profile data', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('bd0b2f6e-801c-595e-b226-6adcb1030488', 'staff.read', 'View store staff memberships', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c5a2c203-5720-5df4-b67a-ced6aedf27cb', 'reports.read', 'View store reports', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('04994e5e-a2bf-51ef-a967-fd5a05feb013', 'store.settings.manage', 'Manage store-level settings', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c70a4140-3463-56ef-819a-cb84fde6aef0', 'promotions.read', 'View promotions and campaign performance', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('d23db526-dd5c-57cf-bad3-ebc9c13f1a96', 'promotions.manage', 'Create, edit, schedule and pause promotions', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('e47b93ac-7ded-5754-a02c-6443b24fbadd', 'delivery.pricing.read', 'View delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c3faed19-4041-5dd1-9a79-6ec705e7a62a', 'delivery.pricing.manage', 'Configure delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('19bd9301-3d5b-5727-9f4d-b9dd2a6a90bb', 'memberships.manage', 'Manage store memberships and roles ù SOFRA administration only', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'staff.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'reports.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.settings.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'staff.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'reports.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

UPDATE alembic_version SET version_num='d20261111catalog' WHERE alembic_version.version_num = 'c20261111invotp';

-- Running upgrade d20261111catalog -> d20261111src

ALTER TABLE branch_opening_hours ADD COLUMN source VARCHAR(64) DEFAULT 'operator' NOT NULL;

ALTER TABLE branch_opening_hours ADD COLUMN verification_status VARCHAR(16) DEFAULT 'proposed' NOT NULL;

ALTER TABLE branch_opening_hours ADD CONSTRAINT ck_branch_opening_hours_verification_status CHECK (verification_status IN ('proposed', 'confirmed', 'rejected'));

CREATE TABLE source_import_batches (
    id UUID NOT NULL, 
    source_id VARCHAR(64) NOT NULL, 
    source_path VARCHAR(512) NOT NULL, 
    source_sha256 VARCHAR(64) NOT NULL, 
    source_content TEXT NOT NULL, 
    parser_version VARCHAR(32) NOT NULL, 
    status VARCHAR(24) NOT NULL, 
    restaurant_count INTEGER NOT NULL, 
    menu_count INTEGER NOT NULL, 
    item_count INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_source_import_batch_version UNIQUE (source_id, source_sha256, parser_version)
);

CREATE TABLE source_restaurants (
    id UUID NOT NULL, 
    batch_id UUID NOT NULL, 
    source_line INTEGER NOT NULL, 
    source_name VARCHAR(512) NOT NULL, 
    review_flags JSON NOT NULL, 
    review_status VARCHAR(24) DEFAULT 'needs_review' NOT NULL, 
    hours_proposal_type VARCHAR(32), 
    hours_proposal_status VARCHAR(16) DEFAULT 'not_proposed' NOT NULL, 
    hours_proposal_source VARCHAR(64), 
    hours_proposal JSON, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_source_restaurants_hours_proposal_status CHECK (hours_proposal_status IN ('not_proposed', 'proposed')), 
    CONSTRAINT ck_source_restaurants_review_status CHECK (review_status = 'needs_review'), 
    CONSTRAINT fk_source_restaurants_batch FOREIGN KEY(batch_id) REFERENCES source_import_batches (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_source_restaurant_batch_line UNIQUE (batch_id, source_line), 
    CONSTRAINT uq_source_restaurant_batch_id UNIQUE (batch_id, id)
);

CREATE TABLE source_menus (
    id UUID NOT NULL, 
    batch_id UUID NOT NULL, 
    restaurant_id UUID NOT NULL, 
    source_line INTEGER NOT NULL, 
    source_name VARCHAR(512) NOT NULL, 
    review_status VARCHAR(24) DEFAULT 'needs_review' NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_source_menus_batch FOREIGN KEY(batch_id) REFERENCES source_import_batches (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_source_menus_restaurant FOREIGN KEY(batch_id, restaurant_id) REFERENCES source_restaurants (batch_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_source_menu_batch_line UNIQUE (batch_id, source_line), 
    CONSTRAINT uq_source_menu_batch_id UNIQUE (batch_id, id)
);

CREATE TABLE source_catalog_items (
    id UUID NOT NULL, 
    batch_id UUID NOT NULL, 
    restaurant_id UUID NOT NULL, 
    menu_id UUID, 
    source_line INTEGER NOT NULL, 
    source_end_line INTEGER NOT NULL, 
    source_label VARCHAR(512), 
    source_body TEXT NOT NULL, 
    source_raw TEXT NOT NULL, 
    source_record_sha256 VARCHAR(64) NOT NULL, 
    price_amount NUMERIC(10, 3), 
    currency VARCHAR(3), 
    price_source_text VARCHAR(512), 
    price_parse_status VARCHAR(16) NOT NULL, 
    review_status VARCHAR(24) DEFAULT 'needs_review' NOT NULL, 
    review_flags JSON NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_source_items_price_parse_status CHECK (price_parse_status IN ('parsed', 'missing', 'invalid')), 
    CONSTRAINT ck_source_items_price_value_consistency CHECK ((price_parse_status = 'parsed' AND price_amount > 0 AND currency = 'JOD') OR (price_parse_status <> 'parsed' AND price_amount IS NULL AND currency IS NULL)), 
    CONSTRAINT ck_source_items_review_status CHECK (review_status IN ('needs_review', 'incomplete')), 
    CONSTRAINT fk_source_items_batch FOREIGN KEY(batch_id) REFERENCES source_import_batches (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_source_items_restaurant FOREIGN KEY(batch_id, restaurant_id) REFERENCES source_restaurants (batch_id, id) ON DELETE RESTRICT, 
    CONSTRAINT fk_source_items_menu FOREIGN KEY(batch_id, menu_id) REFERENCES source_menus (batch_id, id) ON DELETE RESTRICT, 
    CONSTRAINT uq_source_item_batch_line UNIQUE (batch_id, source_line)
);

UPDATE alembic_version SET version_num='d20261111src' WHERE alembic_version.version_num = 'd20261111catalog';

-- Running upgrade d20261111src -> d20261114zrq

ALTER TABLE stores ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE brands ADD COLUMN is_test_data BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE brands ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE brands ADD COLUMN source_restaurant_id UUID;

ALTER TABLE branches ADD COLUMN city VARCHAR(120);

ALTER TABLE branches ADD COLUMN district VARCHAR(120);

ALTER TABLE branches ADD COLUMN contact_label VARCHAR(80);

ALTER TABLE branches ADD COLUMN is_test_data BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE branches ADD COLUMN test_data_retired BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE branches ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE branches ADD COLUMN data_verification_status VARCHAR(24) DEFAULT 'unverified' NOT NULL;

ALTER TABLE branches ADD COLUMN location_source VARCHAR(64);

ALTER TABLE branches ADD COLUMN test_service_status VARCHAR(16) DEFAULT 'unknown' NOT NULL;

ALTER TABLE branches ADD COLUMN delivery_radius_m INTEGER;

ALTER TABLE branches ADD COLUMN delivery_fee NUMERIC(10, 3);

ALTER TABLE branches ADD COLUMN delivery_policy_source VARCHAR(64);

ALTER TABLE menus ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE menus ADD COLUMN source_menu_id UUID;

ALTER TABLE categories ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE categories ADD COLUMN classification_source VARCHAR(64);

ALTER TABLE items ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE items ADD COLUMN source_item_id UUID;

ALTER TABLE branch_items ADD COLUMN test_data_key VARCHAR(128);

ALTER TABLE branch_items ADD COLUMN source_item_id UUID;

ALTER TABLE branches ADD CONSTRAINT ck_branches_data_verification_status CHECK (data_verification_status IN ('unverified', 'test_fixture', 'verified'));

ALTER TABLE branches ADD CONSTRAINT ck_branches_test_service_status CHECK (test_service_status IN ('unknown', 'open', 'closed', 'unavailable'));

ALTER TABLE branches ADD CONSTRAINT ck_branches_test_retirement_scope CHECK (NOT test_data_retired OR is_test_data);

ALTER TABLE branches ADD CONSTRAINT ck_branches_delivery_radius_positive CHECK (delivery_radius_m IS NULL OR delivery_radius_m > 0);

ALTER TABLE branches ADD CONSTRAINT ck_branches_delivery_fee_nonnegative CHECK (delivery_fee IS NULL OR delivery_fee >= 0);

ALTER TABLE stores ADD CONSTRAINT uq_stores_test_data_key UNIQUE (test_data_key);

ALTER TABLE brands ADD CONSTRAINT uq_brands_test_data_key UNIQUE (test_data_key);

ALTER TABLE branches ADD CONSTRAINT uq_branches_test_data_key UNIQUE (test_data_key);

ALTER TABLE menus ADD CONSTRAINT uq_menus_test_data_key UNIQUE (test_data_key);

ALTER TABLE categories ADD CONSTRAINT uq_categories_test_data_key UNIQUE (test_data_key);

ALTER TABLE items ADD CONSTRAINT uq_items_test_data_key UNIQUE (test_data_key);

ALTER TABLE branch_items ADD CONSTRAINT uq_branch_items_test_data_key UNIQUE (test_data_key);

ALTER TABLE brands ADD CONSTRAINT fk_brands_source_restaurant FOREIGN KEY(source_restaurant_id) REFERENCES source_restaurants (id) ON DELETE RESTRICT;

ALTER TABLE menus ADD CONSTRAINT fk_menus_source_menu FOREIGN KEY(source_menu_id) REFERENCES source_menus (id) ON DELETE RESTRICT;

ALTER TABLE items ADD CONSTRAINT fk_items_source_item FOREIGN KEY(source_item_id) REFERENCES source_catalog_items (id) ON DELETE RESTRICT;

ALTER TABLE branch_items ADD CONSTRAINT fk_branch_items_source_item FOREIGN KEY(source_item_id) REFERENCES source_catalog_items (id) ON DELETE RESTRICT;

UPDATE alembic_version SET version_num='d20261114zrq' WHERE alembic_version.version_num = 'd20261111src';

-- Running upgrade d20261114zrq -> d20261115ord

CREATE TABLE orders (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    store_id UUID NOT NULL, 
    status VARCHAR(24) DEFAULT 'pending' NOT NULL, 
    payment_status VARCHAR(16) DEFAULT 'unpaid' NOT NULL, 
    currency VARCHAR(3) NOT NULL, 
    subtotal NUMERIC(10, 3) NOT NULL, 
    delivery_fee NUMERIC(10, 3) NOT NULL, 
    total NUMERIC(10, 3) NOT NULL, 
    delivery_address VARCHAR(512) NOT NULL, 
    latitude NUMERIC(10, 7) NOT NULL, 
    longitude NUMERIC(10, 7) NOT NULL, 
    delivery_location geometry(POINT,4326) NOT NULL, 
    delivery_fee_source VARCHAR(64) NOT NULL, 
    is_test_order BOOLEAN DEFAULT true NOT NULL, 
    idempotency_key VARCHAR(128) NOT NULL, 
    request_hash VARCHAR(64) NOT NULL, 
    cancel_request_by VARCHAR(16), 
    cancel_request_status VARCHAR(16), 
    cancel_request_reason TEXT, 
    cancel_request_created_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_orders_status CHECK (status IN ('pending', 'accepted', 'preparing', 'ready', 'out_for_delivery', 'delivered', 'rejected', 'cancelled')), 
    CONSTRAINT ck_orders_payment_status CHECK (payment_status IN ('unpaid', 'pending', 'paid', 'failed', 'refunded')), 
    CONSTRAINT ck_orders_cancel_request_by CHECK (cancel_request_by IS NULL OR cancel_request_by IN ('customer', 'store')), 
    CONSTRAINT ck_orders_cancel_request_status CHECK (cancel_request_status IS NULL OR cancel_request_status IN ('pending', 'approved', 'rejected')), 
    CONSTRAINT ck_orders_subtotal_nonnegative CHECK (subtotal >= 0), 
    CONSTRAINT ck_orders_delivery_fee_nonnegative CHECK (delivery_fee >= 0), 
    CONSTRAINT ck_orders_total_nonnegative CHECK (total >= 0), 
    CONSTRAINT ck_orders_delivery_coordinates CHECK (latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180), 
    CONSTRAINT ck_orders_test_only CHECK (is_test_order IS TRUE), 
    FOREIGN KEY(customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_orders_customer_idempotency_key UNIQUE (customer_id, idempotency_key)
);

CREATE INDEX ix_orders_customer_created ON orders (customer_id, created_at);

CREATE INDEX ix_orders_store_created ON orders (store_id, created_at);

CREATE INDEX ix_orders_status_created ON orders (status, created_at);

CREATE INDEX ix_orders_delivery_location_gist ON orders USING gist (delivery_location);

CREATE TABLE order_items (
    id UUID NOT NULL, 
    order_id UUID NOT NULL, 
    item_id UUID NOT NULL, 
    item_name VARCHAR(160) NOT NULL, 
    item_description TEXT, 
    quantity INTEGER NOT NULL, 
    unit_price NUMERIC(10, 3) NOT NULL, 
    currency VARCHAR(3) NOT NULL, 
    line_total NUMERIC(10, 3) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_order_items_quantity_positive CHECK (quantity > 0), 
    CONSTRAINT ck_order_items_unit_price_positive CHECK (unit_price > 0), 
    CONSTRAINT ck_order_items_line_total_positive CHECK (line_total > 0), 
    FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE RESTRICT
);

CREATE INDEX ix_order_items_order_id ON order_items (order_id);

CREATE TABLE order_events (
    id UUID NOT NULL, 
    order_id UUID NOT NULL, 
    actor_user_id UUID NOT NULL, 
    actor_type VARCHAR(16) NOT NULL, 
    event_type VARCHAR(32) NOT NULL, 
    previous_status VARCHAR(24), 
    new_status VARCHAR(24) NOT NULL, 
    reason TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_order_events_actor_type CHECK (actor_type IN ('customer', 'store', 'admin')), 
    CONSTRAINT ck_order_events_event_type CHECK (event_type IN ('status_transition', 'cancellation_requested', 'cancellation_decision')), 
    FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE INDEX ix_order_events_order_created ON order_events (order_id, created_at);

UPDATE alembic_version SET version_num='d20261115ord' WHERE alembic_version.version_num = 'd20261114zrq';

-- Running upgrade d20261115ord -> d20261116storebranch

ALTER TABLE branches DROP CONSTRAINT uq_branches_store_id;

CREATE INDEX ix_branches_store_id ON branches (store_id);

UPDATE alembic_version SET version_num='d20261116storebranch' WHERE alembic_version.version_num = 'd20261115ord';

-- Running upgrade d20261116storebranch -> d20261117assistantmemory

CREATE TABLE assistant_memory_consents (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    enabled BOOLEAN DEFAULT false NOT NULL, 
    allowed_scopes JSONB DEFAULT '[]'::jsonb NOT NULL, 
    consent_text_version VARCHAR(64), 
    granted_at TIMESTAMP WITH TIME ZONE, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    CONSTRAINT uq_assistant_memory_consents_user_id UNIQUE (user_id)
);

CREATE INDEX ix_assistant_memory_consents_user_enabled ON assistant_memory_consents (user_id, enabled);

CREATE TABLE assistant_memory_records (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    scope VARCHAR(32) DEFAULT 'preferences' NOT NULL, 
    key VARCHAR(120), 
    value_text TEXT NOT NULL, 
    source VARCHAR(32) DEFAULT 'user' NOT NULL, 
    active BOOLEAN DEFAULT true NOT NULL, 
    metadata_json JSONB DEFAULT '{}'::jsonb NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    deleted_at TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_assistant_memory_records_source CHECK (source IN ('user', 'system', 'assistant_confirmed')), 
    CONSTRAINT ck_assistant_memory_records_value_not_empty CHECK (char_length(value_text) > 0), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_assistant_memory_records_user_id ON assistant_memory_records (user_id);

CREATE INDEX ix_assistant_memory_records_user_scope ON assistant_memory_records (user_id, scope);

UPDATE alembic_version SET version_num='d20261117assistantmemory' WHERE alembic_version.version_num = 'd20261116storebranch';

-- Running upgrade c20261111invotp -> c20261112perm

INSERT INTO permissions (id, key, description, is_active) VALUES ('7a9df5fe-83d4-5568-a595-e1cb4daab433', 'orders.read', 'View store orders', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('7faaf3b0-af53-521f-8b49-307e007e495e', 'orders.manage', 'Create and update store orders', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('f2bf55c0-20bc-5988-908e-2ffc05654ff5', 'menu.read', 'View the store menu', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('fa9a7d4b-9744-532b-9177-5d6cd6a2a123', 'menu.manage', 'Create, update and remove menu items', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c7771581-a9af-5899-9371-65af30ec263d', 'store.profile.read', 'View store profile data', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('853c3ecc-df15-561b-aa8e-827183aaa994', 'store.profile.manage', 'Edit store profile data', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('bd0b2f6e-801c-595e-b226-6adcb1030488', 'staff.read', 'View store staff memberships', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c5a2c203-5720-5df4-b67a-ced6aedf27cb', 'reports.read', 'View store reports', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('04994e5e-a2bf-51ef-a967-fd5a05feb013', 'store.settings.manage', 'Manage store-level settings', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c70a4140-3463-56ef-819a-cb84fde6aef0', 'promotions.read', 'View promotions and campaign performance', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('d23db526-dd5c-57cf-bad3-ebc9c13f1a96', 'promotions.manage', 'Create, edit, schedule and pause promotions', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('e47b93ac-7ded-5754-a02c-6443b24fbadd', 'delivery.pricing.read', 'View delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c3faed19-4041-5dd1-9a79-6ec705e7a62a', 'delivery.pricing.manage', 'Configure delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('19bd9301-3d5b-5727-9f4d-b9dd2a6a90bb', 'memberships.manage', 'Manage store memberships and roles ù SOFRA administration only', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'staff.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'reports.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.settings.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'staff.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'reports.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.read' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'orders.manage' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'order_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.read' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'menu.manage' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'store.profile.read' WHERE sr.key = 'menu_staff' ON CONFLICT DO NOTHING;

INSERT INTO alembic_version (version_num) VALUES ('c20261112perm') RETURNING alembic_version.version_num;

-- Running upgrade c20261112perm -> c20261112audit

CREATE FUNCTION public.auth_audit_log_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'auth_audit_logs is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$;

CREATE TRIGGER trg_auth_audit_logs_append_only BEFORE UPDATE OR DELETE ON public.auth_audit_logs FOR EACH ROW EXECUTE FUNCTION public.auth_audit_log_reject_mutation();

CREATE TRIGGER trg_auth_audit_logs_no_truncate BEFORE TRUNCATE ON public.auth_audit_logs FOR EACH STATEMENT EXECUTE FUNCTION public.auth_audit_log_reject_mutation();

CREATE FUNCTION public.auth_audit_log_purge_ids(p_ids uuid[]) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            removed integer := 0;
        BEGIN
            IF p_ids IS NULL OR cardinality(p_ids) = 0 THEN
                RETURN 0;
            END IF;
            ALTER TABLE public.auth_audit_logs DISABLE TRIGGER trg_auth_audit_logs_append_only;
            DELETE FROM public.auth_audit_logs WHERE id = ANY(p_ids);
            GET DIAGNOSTICS removed = ROW_COUNT;
            ALTER TABLE public.auth_audit_logs ENABLE TRIGGER trg_auth_audit_logs_append_only;
            RETURN removed;
        EXCEPTION WHEN OTHERS THEN
            ALTER TABLE public.auth_audit_logs ENABLE TRIGGER trg_auth_audit_logs_append_only;
            RAISE;
        END;
        $$;

REVOKE ALL ON FUNCTION public.auth_audit_log_purge_ids(uuid[]) FROM PUBLIC;

UPDATE alembic_version SET version_num='c20261112audit' WHERE alembic_version.version_num = 'c20261112perm';

-- Running upgrade c20261112audit -> c20261113mfa

ALTER TABLE refresh_sessions ADD COLUMN mfa_verified BOOLEAN DEFAULT false NOT NULL;

CREATE TABLE admin_mfa_credentials (
    user_id UUID NOT NULL, 
    encrypted_secret BYTEA NOT NULL, 
    enabled_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    last_used_counter BIGINT, 
    failed_attempts INTEGER DEFAULT '0' NOT NULL, 
    blocked_until TIMESTAMP WITH TIME ZONE, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (user_id), 
    CONSTRAINT ck_admin_mfa_credentials_secret_ciphertext CHECK (length(encrypted_secret) >= 29), 
    CONSTRAINT ck_admin_mfa_credentials_failed_attempts CHECK (failed_attempts >= 0), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE TABLE admin_mfa_login_challenges (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    purpose VARCHAR(16) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    consumed_at TIMESTAMP WITH TIME ZONE, 
    failed_attempts INTEGER DEFAULT '0' NOT NULL, 
    blocked_until TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_admin_mfa_login_challenges_hash_length CHECK (length(token_hash) = 64), 
    CONSTRAINT ck_admin_mfa_login_challenges_purpose CHECK (purpose IN ('login', 'enrollment')), 
    CONSTRAINT ck_admin_mfa_login_challenges_failed_attempts CHECK (failed_attempts >= 0), 
    CONSTRAINT ck_admin_mfa_login_challenges_expiry CHECK (expires_at > created_at), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    UNIQUE (token_hash)
);

CREATE INDEX ix_admin_mfa_login_challenges_user_expiry ON admin_mfa_login_challenges (user_id, expires_at);

CREATE TABLE admin_mfa_enrollment_requests (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    requested_by_user_id UUID NOT NULL, 
    encrypted_secret BYTEA NOT NULL, 
    last_used_counter BIGINT, 
    replaces_existing BOOLEAN DEFAULT false NOT NULL, 
    requested_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    approved_by_user_id UUID, 
    approved_at TIMESTAMP WITH TIME ZONE, 
    rejected_by_user_id UUID, 
    rejected_at TIMESTAMP WITH TIME ZONE, 
    activated_at TIMESTAMP WITH TIME ZONE, 
    failed_attempts INTEGER DEFAULT '0' NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_admin_mfa_enrollment_requests_secret_ciphertext CHECK (length(encrypted_secret) >= 29), 
    CONSTRAINT ck_admin_mfa_enrollment_requests_expiry CHECK (expires_at > requested_at), 
    CONSTRAINT ck_admin_mfa_enrollment_requests_single_decision CHECK (approved_at IS NULL OR rejected_at IS NULL), 
    CONSTRAINT ck_admin_mfa_enrollment_requests_approval_required CHECK (activated_at IS NULL OR approved_at IS NOT NULL), 
    CONSTRAINT ck_admin_mfa_enrollment_requests_failed_attempts CHECK (failed_attempts >= 0), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    FOREIGN KEY(requested_by_user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(approved_by_user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(rejected_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE INDEX ix_admin_mfa_enrollment_requests_subject_state ON admin_mfa_enrollment_requests (user_id, requested_at);

ALTER TABLE admin_mfa_login_challenges ADD COLUMN enrollment_request_id UUID;

ALTER TABLE admin_mfa_login_challenges ADD CONSTRAINT fk_admin_mfa_login_challenges_enrollment_request FOREIGN KEY(enrollment_request_id) REFERENCES admin_mfa_enrollment_requests (id) ON DELETE CASCADE;

UPDATE alembic_version SET version_num='c20261113mfa' WHERE alembic_version.version_num = 'c20261112audit';

-- Running upgrade c20261113mfa, d20261117assistantmemory -> d20261120pyld

CREATE TABLE loyalty_tiers (
    id UUID NOT NULL, 
    key VARCHAR(32) NOT NULL, 
    name VARCHAR(80) NOT NULL, 
    rank INTEGER NOT NULL, 
    min_lifetime_points INTEGER DEFAULT '0' NOT NULL, 
    earn_multiplier NUMERIC(5, 3) DEFAULT '1' NOT NULL, 
    discount_percent NUMERIC(5, 2) DEFAULT '0' NOT NULL, 
    free_delivery_threshold NUMERIC(10, 3), 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_loyalty_tiers_rank_nonnegative CHECK (rank >= 0), 
    CONSTRAINT ck_loyalty_tiers_min_points_nonnegative CHECK (min_lifetime_points >= 0), 
    CONSTRAINT ck_loyalty_tiers_earn_multiplier CHECK (earn_multiplier >= 1 AND earn_multiplier <= 10), 
    CONSTRAINT ck_loyalty_tiers_discount_percent CHECK (discount_percent >= 0 AND discount_percent <= 100), 
    CONSTRAINT uq_loyalty_tiers_key UNIQUE (key), 
    CONSTRAINT uq_loyalty_tiers_rank UNIQUE (rank)
);

CREATE TABLE loyalty_program_settings (
    id SMALLSERIAL NOT NULL, 
    points_per_currency_unit NUMERIC(9, 3) DEFAULT '1' NOT NULL, 
    redemption_value_per_point NUMERIC(9, 6) DEFAULT '0.005' NOT NULL, 
    max_redeem_percent NUMERIC(5, 2) DEFAULT '50' NOT NULL, 
    min_redeem_points INTEGER DEFAULT '100' NOT NULL, 
    points_expiry_days INTEGER DEFAULT '365' NOT NULL, 
    referral_reward_points INTEGER DEFAULT '0' NOT NULL, 
    referred_bonus_points INTEGER DEFAULT '0' NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_by_user_id UUID, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_loyalty_program_single_row CHECK (id = 1), 
    CONSTRAINT ck_loyalty_program_points_rate_nonnegative CHECK (points_per_currency_unit >= 0), 
    CONSTRAINT ck_loyalty_program_redeem_value_nonnegative CHECK (redemption_value_per_point >= 0), 
    CONSTRAINT ck_loyalty_program_max_redeem_percent CHECK (max_redeem_percent >= 0 AND max_redeem_percent <= 100), 
    CONSTRAINT ck_loyalty_program_min_redeem CHECK (min_redeem_points >= 0), 
    CONSTRAINT ck_loyalty_program_expiry_nonnegative CHECK (points_expiry_days >= 0), 
    CONSTRAINT ck_loyalty_program_referral_points CHECK (referral_reward_points >= 0 AND referred_bonus_points >= 0), 
    FOREIGN KEY(updated_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE loyalty_rewards (
    id UUID NOT NULL, 
    store_id UUID, 
    name VARCHAR(160) NOT NULL, 
    description TEXT, 
    reward_type VARCHAR(24) NOT NULL, 
    value NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    points_cost INTEGER NOT NULL, 
    min_order_subtotal NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_loyalty_rewards_type CHECK (reward_type IN ('fixed_discount', 'free_delivery')), 
    CONSTRAINT ck_loyalty_rewards_cost_positive CHECK (points_cost > 0), 
    CONSTRAINT ck_loyalty_rewards_value_nonnegative CHECK (value >= 0), 
    CONSTRAINT ck_loyalty_rewards_min_order_nonnegative CHECK (min_order_subtotal >= 0), 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT
);

CREATE INDEX ix_loyalty_rewards_store_active ON loyalty_rewards (store_id, is_active);

CREATE TABLE loyalty_accounts (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    tier_id UUID, 
    points_balance INTEGER DEFAULT '0' NOT NULL, 
    lifetime_points INTEGER DEFAULT '0' NOT NULL, 
    version INTEGER DEFAULT '1' NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_loyalty_accounts_balance_nonnegative CHECK (points_balance >= 0), 
    CONSTRAINT ck_loyalty_accounts_lifetime_nonnegative CHECK (lifetime_points >= 0), 
    CONSTRAINT ck_loyalty_accounts_version_positive CHECK (version >= 1), 
    FOREIGN KEY(customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(tier_id) REFERENCES loyalty_tiers (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_loyalty_accounts_customer UNIQUE (customer_id)
);

CREATE INDEX ix_loyalty_accounts_tier ON loyalty_accounts (tier_id);

CREATE TABLE loyalty_ledger_entries (
    id UUID NOT NULL, 
    account_id UUID NOT NULL, 
    order_id UUID, 
    reward_id UUID, 
    entry_type VARCHAR(16) NOT NULL, 
    points INTEGER NOT NULL, 
    balance_after INTEGER NOT NULL, 
    idempotency_key VARCHAR(160) NOT NULL, 
    reason TEXT, 
    expires_at TIMESTAMP WITH TIME ZONE, 
    source_entry_id UUID, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_loyalty_ledger_entry_type CHECK (entry_type IN ('earn', 'redeem', 'expire', 'reverse', 'adjust')), 
    CONSTRAINT ck_loyalty_ledger_points_nonzero CHECK (points <> 0), 
    CONSTRAINT ck_loyalty_ledger_balance_nonnegative CHECK (balance_after >= 0), 
    CONSTRAINT ck_loyalty_ledger_sign CHECK ((entry_type = 'redeem' AND points < 0) OR (entry_type = 'expire' AND points < 0) OR (entry_type IN ('earn') AND points > 0) OR entry_type IN ('reverse', 'adjust')), 
    FOREIGN KEY(account_id) REFERENCES loyalty_accounts (id) ON DELETE RESTRICT, 
    FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    FOREIGN KEY(reward_id) REFERENCES loyalty_rewards (id) ON DELETE RESTRICT, 
    FOREIGN KEY(source_entry_id) REFERENCES loyalty_ledger_entries (id) ON DELETE RESTRICT, 
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    CONSTRAINT uq_loyalty_ledger_idempotency_key UNIQUE (idempotency_key)
);

CREATE INDEX ix_loyalty_ledger_account_created ON loyalty_ledger_entries (account_id, created_at);

CREATE INDEX ix_loyalty_ledger_order ON loyalty_ledger_entries (order_id);

CREATE INDEX ix_loyalty_ledger_expiry ON loyalty_ledger_entries (expires_at);

CREATE TABLE referral_codes (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    code VARCHAR(16) NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_referral_codes_format CHECK (code ~ '^[A-Z0-9]{6,16}$'), 
    FOREIGN KEY(customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_referral_codes_code UNIQUE (code), 
    CONSTRAINT uq_referral_codes_customer UNIQUE (customer_id)
);

CREATE TABLE referrals (
    id UUID NOT NULL, 
    code_id UUID NOT NULL, 
    referrer_customer_id UUID NOT NULL, 
    referred_customer_id UUID NOT NULL, 
    status VARCHAR(16) DEFAULT 'pending' NOT NULL, 
    qualifying_order_id UUID, 
    referrer_reward_points INTEGER DEFAULT '0' NOT NULL, 
    referred_reward_points INTEGER DEFAULT '0' NOT NULL, 
    rejection_reason TEXT, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    qualified_at TIMESTAMP WITH TIME ZONE, 
    rewarded_at TIMESTAMP WITH TIME ZONE, 
    reversed_at TIMESTAMP WITH TIME ZONE, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_referrals_status CHECK (status IN ('pending', 'qualified', 'rewarded', 'reversed', 'rejected')), 
    CONSTRAINT ck_referrals_no_self_referral CHECK (referrer_customer_id <> referred_customer_id), 
    CONSTRAINT ck_referrals_points_nonnegative CHECK (referrer_reward_points >= 0 AND referred_reward_points >= 0), 
    FOREIGN KEY(code_id) REFERENCES referral_codes (id) ON DELETE RESTRICT, 
    FOREIGN KEY(referrer_customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(referred_customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    FOREIGN KEY(qualifying_order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_referrals_referred_customer UNIQUE (referred_customer_id)
);

CREATE INDEX ix_referrals_referrer_status ON referrals (referrer_customer_id, status);

CREATE TABLE promotions (
    id UUID NOT NULL, 
    store_id UUID, 
    name VARCHAR(160) NOT NULL, 
    description TEXT, 
    promotion_type VARCHAR(24) NOT NULL, 
    applies_to VARCHAR(16) DEFAULT 'order' NOT NULL, 
    status VARCHAR(16) DEFAULT 'draft' NOT NULL, 
    currency VARCHAR(3) DEFAULT 'JOD' NOT NULL, 
    code VARCHAR(40), 
    percent_off NUMERIC(5, 2), 
    amount_off NUMERIC(10, 3), 
    max_discount_amount NUMERIC(10, 3), 
    min_order_subtotal NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    starts_at TIMESTAMP WITH TIME ZONE, 
    ends_at TIMESTAMP WITH TIME ZONE, 
    weekday_mask INTEGER DEFAULT '127' NOT NULL, 
    daily_start_time TIME WITHOUT TIME ZONE, 
    daily_end_time TIME WITHOUT TIME ZONE, 
    total_redemption_limit INTEGER, 
    per_customer_limit INTEGER, 
    first_order_only BOOLEAN DEFAULT 'false' NOT NULL, 
    new_customer_only BOOLEAN DEFAULT 'false' NOT NULL, 
    min_loyalty_tier_rank INTEGER, 
    priority INTEGER DEFAULT '100' NOT NULL, 
    stackable BOOLEAN DEFAULT 'true' NOT NULL, 
    exclusion_group VARCHAR(64), 
    auto_apply BOOLEAN DEFAULT 'true' NOT NULL, 
    version INTEGER DEFAULT '1' NOT NULL, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_promotions_type CHECK (promotion_type IN ('percent', 'fixed', 'free_delivery', 'delivery_percent', 'delivery_fixed')), 
    CONSTRAINT ck_promotions_scope CHECK (applies_to IN ('order', 'item', 'category', 'delivery')), 
    CONSTRAINT ck_promotions_status CHECK (status IN ('draft', 'scheduled', 'active', 'paused', 'ended')), 
    CONSTRAINT ck_promotions_scope_type_consistency CHECK ((applies_to = 'delivery') = (promotion_type IN ('free_delivery', 'delivery_percent', 'delivery_fixed'))), 
    CONSTRAINT ck_promotions_discount_shape CHECK ((promotion_type IN ('percent', 'delivery_percent') AND percent_off IS NOT NULL AND percent_off > 0 AND percent_off <= 100) OR (promotion_type IN ('fixed', 'delivery_fixed') AND amount_off IS NOT NULL AND amount_off > 0) OR (promotion_type = 'free_delivery' AND percent_off IS NULL AND amount_off IS NULL)), 
    CONSTRAINT ck_promotions_currency CHECK (currency ~ '^[A-Z]{3}$'), 
    CONSTRAINT ck_promotions_min_order_nonnegative CHECK (min_order_subtotal >= 0), 
    CONSTRAINT ck_promotions_max_discount_positive CHECK (max_discount_amount IS NULL OR max_discount_amount > 0), 
    CONSTRAINT ck_promotions_total_limit_nonnegative CHECK (total_redemption_limit IS NULL OR total_redemption_limit >= 0), 
    CONSTRAINT ck_promotions_customer_limit_nonnegative CHECK (per_customer_limit IS NULL OR per_customer_limit >= 0), 
    CONSTRAINT ck_promotions_weekday_mask CHECK (weekday_mask BETWEEN 0 AND 127), 
    CONSTRAINT ck_promotions_daily_window_pair CHECK ((daily_start_time IS NULL) = (daily_end_time IS NULL)), 
    CONSTRAINT ck_promotions_dates_ordered CHECK (starts_at IS NULL OR ends_at IS NULL OR ends_at > starts_at), 
    CONSTRAINT ck_promotions_code_format CHECK (code IS NULL OR code ~ '^[A-Z0-9][A-Z0-9_-]{2,39}$'), 
    CONSTRAINT ck_promotions_version_positive CHECK (version >= 1), 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT, 
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    CONSTRAINT uq_promotions_code UNIQUE (code)
);

CREATE INDEX ix_promotions_store_status ON promotions (store_id, status);

CREATE INDEX ix_promotions_window ON promotions (status, starts_at, ends_at);

CREATE TABLE promotion_branches (
    promotion_id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    PRIMARY KEY (promotion_id, branch_id), 
    FOREIGN KEY(promotion_id) REFERENCES promotions (id) ON DELETE CASCADE, 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE CASCADE
);

CREATE TABLE promotion_items (
    promotion_id UUID NOT NULL, 
    item_id UUID NOT NULL, 
    PRIMARY KEY (promotion_id, item_id), 
    FOREIGN KEY(promotion_id) REFERENCES promotions (id) ON DELETE CASCADE, 
    FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE
);

CREATE INDEX ix_promotion_items_item ON promotion_items (item_id);

CREATE TABLE promotion_categories (
    promotion_id UUID NOT NULL, 
    category_id UUID NOT NULL, 
    PRIMARY KEY (promotion_id, category_id), 
    FOREIGN KEY(promotion_id) REFERENCES promotions (id) ON DELETE CASCADE, 
    FOREIGN KEY(category_id) REFERENCES categories (id) ON DELETE CASCADE
);

CREATE INDEX ix_promotion_categories_category ON promotion_categories (category_id);

CREATE TABLE promotion_redemptions (
    id UUID NOT NULL, 
    promotion_id UUID NOT NULL, 
    order_id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    code_used VARCHAR(40), 
    discount_amount NUMERIC(10, 3) NOT NULL, 
    delivery_discount NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    status VARCHAR(16) DEFAULT 'applied' NOT NULL, 
    snapshot JSONB NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    reversed_at TIMESTAMP WITH TIME ZONE, 
    reversal_reason TEXT, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_promotion_redemptions_status CHECK (status IN ('applied', 'reversed')), 
    CONSTRAINT ck_promotion_redemptions_amount_nonnegative CHECK (discount_amount >= 0), 
    CONSTRAINT ck_promotion_redemptions_delivery_nonnegative CHECK (delivery_discount >= 0), 
    CONSTRAINT ck_promotion_redemptions_reversal_state CHECK (reversed_at IS NULL OR status = 'reversed'), 
    FOREIGN KEY(promotion_id) REFERENCES promotions (id) ON DELETE RESTRICT, 
    FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    FOREIGN KEY(customer_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_promotion_redemptions_order UNIQUE (promotion_id, order_id)
);

CREATE INDEX ix_promotion_redemptions_customer ON promotion_redemptions (customer_id, created_at);

CREATE INDEX ix_promotion_redemptions_promotion ON promotion_redemptions (promotion_id, created_at);

CREATE TABLE delivery_pricing_policies (
    id UUID NOT NULL, 
    store_id UUID, 
    branch_id UUID, 
    scope_key VARCHAR(16) DEFAULT 'global' NOT NULL, 
    name VARCHAR(160) NOT NULL, 
    currency VARCHAR(3) DEFAULT 'JOD' NOT NULL, 
    base_fee NUMERIC(10, 3) NOT NULL, 
    included_distance_m INTEGER DEFAULT '0' NOT NULL, 
    per_km_fee NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    min_fee NUMERIC(10, 3) DEFAULT '0' NOT NULL, 
    max_fee NUMERIC(10, 3), 
    free_delivery_threshold NUMERIC(10, 3), 
    fuel_reference_price_per_litre NUMERIC(9, 4), 
    fuel_surcharge_per_km NUMERIC(9, 4), 
    fuel_surcharge_cap NUMERIC(10, 3), 
    status VARCHAR(16) DEFAULT 'draft' NOT NULL, 
    effective_from TIMESTAMP WITH TIME ZONE, 
    effective_to TIMESTAMP WITH TIME ZONE, 
    version INTEGER DEFAULT '1' NOT NULL, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_delivery_pricing_policies_status CHECK (status IN ('draft', 'active', 'paused', 'archived')), 
    CONSTRAINT ck_delivery_pricing_policies_currency CHECK (currency ~ '^[A-Z]{3}$'), 
    CONSTRAINT ck_delivery_pricing_policies_fees_nonnegative CHECK (base_fee >= 0 AND per_km_fee >= 0 AND min_fee >= 0), 
    CONSTRAINT ck_delivery_pricing_policies_included_nonnegative CHECK (included_distance_m >= 0), 
    CONSTRAINT ck_delivery_pricing_policies_max_gte_min CHECK (max_fee IS NULL OR max_fee >= min_fee), 
    CONSTRAINT ck_delivery_pricing_policies_free_threshold CHECK (free_delivery_threshold IS NULL OR free_delivery_threshold >= 0), 
    CONSTRAINT ck_delivery_pricing_policies_fuel_reference_positive CHECK (fuel_reference_price_per_litre IS NULL OR fuel_reference_price_per_litre > 0), 
    CONSTRAINT ck_delivery_pricing_policies_fuel_surcharge_nonnegative CHECK (fuel_surcharge_per_km IS NULL OR fuel_surcharge_per_km >= 0), 
    CONSTRAINT ck_delivery_pricing_policies_fuel_reference_required CHECK (fuel_surcharge_per_km IS NULL OR fuel_reference_price_per_litre IS NOT NULL), 
    CONSTRAINT ck_delivery_pricing_policies_fuel_cap_nonnegative CHECK (fuel_surcharge_cap IS NULL OR fuel_surcharge_cap >= 0), 
    CONSTRAINT ck_delivery_pricing_policies_version_positive CHECK (version >= 1), 
    CONSTRAINT ck_delivery_pricing_policies_branch_requires_store CHECK (branch_id IS NULL OR store_id IS NOT NULL), 
    CONSTRAINT ck_delivery_pricing_policies_effective_window CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from), 
    FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT, 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX uq_delivery_pricing_active_branch ON delivery_pricing_policies (branch_id) WHERE status = 'active' AND branch_id IS NOT NULL;

CREATE UNIQUE INDEX uq_delivery_pricing_active_store ON delivery_pricing_policies (store_id) WHERE status = 'active' AND branch_id IS NULL AND store_id IS NOT NULL;

CREATE UNIQUE INDEX uq_delivery_pricing_active_global ON delivery_pricing_policies (scope_key) WHERE status = 'active' AND branch_id IS NULL AND store_id IS NULL;

CREATE INDEX ix_delivery_pricing_store_status ON delivery_pricing_policies (store_id, status);

CREATE TABLE delivery_zones (
    id UUID NOT NULL, 
    branch_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    boundary geometry(POLYGON,4326) NOT NULL, 
    fee_multiplier NUMERIC(5, 3) DEFAULT '1' NOT NULL, 
    min_fee NUMERIC(10, 3), 
    max_fee NUMERIC(10, 3), 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_delivery_zones_multiplier CHECK (fee_multiplier > 0), 
    CONSTRAINT ck_delivery_zones_min_fee_nonnegative CHECK (min_fee IS NULL OR min_fee >= 0), 
    CONSTRAINT ck_delivery_zones_max_gte_min CHECK (max_fee IS NULL OR min_fee IS NULL OR max_fee >= min_fee), 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    CONSTRAINT uq_delivery_zones_branch_name UNIQUE (branch_id, name)
);

CREATE INDEX ix_delivery_zones_boundary_gist ON delivery_zones USING gist (boundary);

CREATE INDEX ix_delivery_zones_branch_active ON delivery_zones (branch_id, is_active);

CREATE TABLE delivery_fuel_prices (
    id UUID NOT NULL, 
    fuel_type VARCHAR(24) DEFAULT 'diesel' NOT NULL, 
    price_per_litre NUMERIC(9, 4) NOT NULL, 
    previous_price_per_litre NUMERIC(9, 4), 
    effective_from TIMESTAMP WITH TIME ZONE NOT NULL, 
    reason VARCHAR(300) NOT NULL, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_fuel_price_positive CHECK (price_per_litre > 0), 
    CONSTRAINT ck_fuel_price_type CHECK (fuel_type IN ('diesel', 'gasoline_95', 'gasoline_90')), 
    FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_fuel_prices_type_effective ON delivery_fuel_prices (fuel_type, effective_from);

CREATE TABLE delivery_fee_quotes (
    id UUID NOT NULL, 
    order_id UUID, 
    branch_id UUID, 
    customer_id UUID, 
    policy_id UUID, 
    zone_id UUID, 
    fuel_price_id UUID, 
    currency VARCHAR(3) NOT NULL, 
    distance_m INTEGER, 
    fee_total NUMERIC(10, 3), 
    status VARCHAR(16) DEFAULT 'quoted' NOT NULL, 
    failure_reason VARCHAR(300), 
    breakdown JSONB, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_delivery_fee_quotes_status CHECK (status IN ('quoted', 'ordered', 'failed')), 
    CONSTRAINT ck_delivery_fee_quotes_distance_nonnegative CHECK (distance_m IS NULL OR distance_m >= 0), 
    CONSTRAINT ck_delivery_fee_quotes_fee_nonnegative CHECK (fee_total IS NULL OR fee_total >= 0), 
    FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE RESTRICT, 
    FOREIGN KEY(branch_id) REFERENCES branches (id) ON DELETE RESTRICT, 
    FOREIGN KEY(customer_id) REFERENCES users (id) ON DELETE SET NULL, 
    FOREIGN KEY(policy_id) REFERENCES delivery_pricing_policies (id) ON DELETE RESTRICT, 
    FOREIGN KEY(zone_id) REFERENCES delivery_zones (id) ON DELETE RESTRICT, 
    FOREIGN KEY(fuel_price_id) REFERENCES delivery_fuel_prices (id) ON DELETE RESTRICT
);

CREATE INDEX ix_delivery_fee_quotes_branch_created ON delivery_fee_quotes (branch_id, created_at);

CREATE INDEX ix_delivery_fee_quotes_status_created ON delivery_fee_quotes (status, created_at);

CREATE INDEX ix_delivery_fee_quotes_order ON delivery_fee_quotes (order_id);

ALTER TABLE orders ADD COLUMN promotion_discount NUMERIC(10, 3) DEFAULT '0' NOT NULL;

ALTER TABLE orders ADD COLUMN delivery_discount NUMERIC(10, 3) DEFAULT '0' NOT NULL;

ALTER TABLE orders ADD COLUMN loyalty_discount NUMERIC(10, 3) DEFAULT '0' NOT NULL;

ALTER TABLE orders ADD COLUMN discount_total NUMERIC(10, 3) DEFAULT '0' NOT NULL;

ALTER TABLE orders ADD COLUMN loyalty_points_redeemed INTEGER DEFAULT '0' NOT NULL;

ALTER TABLE orders ADD COLUMN coupon_code VARCHAR(40);

ALTER TABLE orders ADD COLUMN delivery_distance_m INTEGER;

ALTER TABLE orders ADD COLUMN delivery_pricing_policy_id UUID;

ALTER TABLE orders ADD CONSTRAINT fk_orders_delivery_pricing_policy FOREIGN KEY(delivery_pricing_policy_id) REFERENCES delivery_pricing_policies (id) ON DELETE RESTRICT;

ALTER TABLE orders ADD COLUMN delivery_fee_breakdown JSONB;

ALTER TABLE orders ADD COLUMN promotion_snapshot JSONB;

ALTER TABLE orders ADD CONSTRAINT ck_orders_discount_total_consistent CHECK (discount_total = promotion_discount + loyalty_discount);

ALTER TABLE orders ADD CONSTRAINT ck_orders_discounts_nonnegative CHECK (promotion_discount >= 0 AND loyalty_discount >= 0 AND delivery_discount >= 0 AND discount_total >= 0);

ALTER TABLE orders ADD CONSTRAINT ck_orders_discount_within_subtotal CHECK (discount_total <= subtotal);

ALTER TABLE orders ADD CONSTRAINT ck_orders_total_consistent CHECK (total = subtotal - discount_total + delivery_fee);

ALTER TABLE orders ADD CONSTRAINT ck_orders_loyalty_points_nonnegative CHECK (loyalty_points_redeemed >= 0);

ALTER TABLE orders ADD CONSTRAINT ck_orders_delivery_distance_nonnegative CHECK (delivery_distance_m IS NULL OR delivery_distance_m >= 0);

ALTER TABLE order_items ADD COLUMN discount_amount NUMERIC(10, 3) DEFAULT '0' NOT NULL;

ALTER TABLE order_items ADD CONSTRAINT ck_order_items_discount_within_line CHECK (discount_amount >= 0 AND discount_amount <= line_total);

CREATE FUNCTION public.loyalty_ledger_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'loyalty_ledger_entries is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$;

CREATE TRIGGER trg_loyalty_ledger_append_only BEFORE UPDATE OR DELETE ON public.loyalty_ledger_entries FOR EACH ROW EXECUTE FUNCTION public.loyalty_ledger_reject_mutation();

CREATE TRIGGER trg_loyalty_ledger_no_truncate BEFORE TRUNCATE ON public.loyalty_ledger_entries FOR EACH STATEMENT EXECUTE FUNCTION public.loyalty_ledger_reject_mutation();

CREATE FUNCTION public.delivery_fuel_price_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'delivery_fuel_prices is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$;

CREATE TRIGGER trg_delivery_fuel_prices_append_only BEFORE UPDATE OR DELETE ON public.delivery_fuel_prices FOR EACH ROW EXECUTE FUNCTION public.delivery_fuel_price_reject_mutation();

CREATE TRIGGER trg_delivery_fuel_prices_no_truncate BEFORE TRUNCATE ON public.delivery_fuel_prices FOR EACH STATEMENT EXECUTE FUNCTION public.delivery_fuel_price_reject_mutation();

INSERT INTO loyalty_program_settings (id, updated_at) VALUES (1, now()) ON CONFLICT (id) DO NOTHING;

INSERT INTO loyalty_tiers (id, key, name, rank, min_lifetime_points) VALUES ('b26cd9b5-87d7-5ff7-b93b-bf7d8e25ffcc', 'bronze', 'Bronze', 0, 0) ON CONFLICT (key) DO NOTHING;

INSERT INTO loyalty_tiers (id, key, name, rank, min_lifetime_points) VALUES ('7f12c2a9-0f73-5912-bbd2-fefda4da60f3', 'silver', 'Silver', 1, 500) ON CONFLICT (key) DO NOTHING;

INSERT INTO loyalty_tiers (id, key, name, rank, min_lifetime_points) VALUES ('443c8bed-e1f5-5ae1-bcbe-462044bd8300', 'gold', 'Gold', 2, 2000) ON CONFLICT (key) DO NOTHING;

INSERT INTO loyalty_tiers (id, key, name, rank, min_lifetime_points) VALUES ('bb191065-148a-59a8-adf5-ef69aff56181', 'platinum', 'Platinum', 3, 5000) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c70a4140-3463-56ef-819a-cb84fde6aef0', 'promotions.read', 'View promotions and campaign performance', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('d23db526-dd5c-57cf-bad3-ebc9c13f1a96', 'promotions.manage', 'Create, edit, schedule and pause promotions', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('e47b93ac-7ded-5754-a02c-6443b24fbadd', 'delivery.pricing.read', 'View delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO permissions (id, key, description, is_active) VALUES ('c3faed19-4041-5dd1-9a79-6ec705e7a62a', 'delivery.pricing.manage', 'Configure delivery pricing policies and zones', true) ON CONFLICT (key) DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.manage' WHERE sr.key = 'owner' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'promotions.manage' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

INSERT INTO store_role_permissions (store_role_id, permission_id) SELECT sr.id, p.id FROM store_roles sr JOIN permissions p ON p.key = 'delivery.pricing.read' WHERE sr.key = 'manager' ON CONFLICT DO NOTHING;

DELETE FROM alembic_version WHERE alembic_version.version_num = 'c20261113mfa';

UPDATE alembic_version SET version_num='d20261120pyld' WHERE alembic_version.version_num = 'd20261117assistantmemory';

COMMIT;

