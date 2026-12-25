BEGIN;

-- Running downgrade d20261120pyld -> c20261113mfa, d20261117assistantmemory

ALTER TABLE order_items DROP CONSTRAINT ck_order_items_discount_within_line;

ALTER TABLE order_items DROP COLUMN discount_amount;

ALTER TABLE orders DROP CONSTRAINT ck_orders_delivery_distance_nonnegative;

ALTER TABLE orders DROP CONSTRAINT ck_orders_loyalty_points_nonnegative;

ALTER TABLE orders DROP CONSTRAINT ck_orders_total_consistent;

ALTER TABLE orders DROP CONSTRAINT ck_orders_discount_within_subtotal;

ALTER TABLE orders DROP CONSTRAINT ck_orders_discounts_nonnegative;

ALTER TABLE orders DROP CONSTRAINT ck_orders_discount_total_consistent;

ALTER TABLE orders DROP COLUMN promotion_snapshot;

ALTER TABLE orders DROP COLUMN delivery_fee_breakdown;

ALTER TABLE orders DROP COLUMN delivery_pricing_policy_id;

ALTER TABLE orders DROP COLUMN delivery_distance_m;

ALTER TABLE orders DROP COLUMN coupon_code;

ALTER TABLE orders DROP COLUMN loyalty_points_redeemed;

ALTER TABLE orders DROP COLUMN discount_total;

ALTER TABLE orders DROP COLUMN loyalty_discount;

ALTER TABLE orders DROP COLUMN delivery_discount;

ALTER TABLE orders DROP COLUMN promotion_discount;

DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_no_truncate ON public.delivery_fuel_prices;

DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_append_only ON public.delivery_fuel_prices;

DROP FUNCTION IF EXISTS public.delivery_fuel_price_reject_mutation();

DROP TRIGGER IF EXISTS trg_loyalty_ledger_no_truncate ON public.loyalty_ledger_entries;

DROP TRIGGER IF EXISTS trg_loyalty_ledger_append_only ON public.loyalty_ledger_entries;

DROP FUNCTION IF EXISTS public.loyalty_ledger_reject_mutation();

DROP INDEX ix_delivery_fee_quotes_order;

DROP INDEX ix_delivery_fee_quotes_status_created;

DROP INDEX ix_delivery_fee_quotes_branch_created;

DROP TABLE delivery_fee_quotes;

DROP INDEX ix_fuel_prices_type_effective;

DROP TABLE delivery_fuel_prices;

DROP INDEX ix_delivery_zones_branch_active;

DROP INDEX ix_delivery_zones_boundary_gist;

DROP TABLE delivery_zones;

DROP INDEX ix_delivery_pricing_store_status;

DROP INDEX uq_delivery_pricing_active_global;

DROP INDEX uq_delivery_pricing_active_store;

DROP INDEX uq_delivery_pricing_active_branch;

DROP TABLE delivery_pricing_policies;

DROP INDEX ix_promotion_redemptions_promotion;

DROP INDEX ix_promotion_redemptions_customer;

DROP TABLE promotion_redemptions;

DROP INDEX ix_promotion_categories_category;

DROP TABLE promotion_categories;

DROP INDEX ix_promotion_items_item;

DROP TABLE promotion_items;

DROP TABLE promotion_branches;

DROP INDEX ix_promotions_window;

DROP INDEX ix_promotions_store_status;

DROP TABLE promotions;

DROP INDEX ix_referrals_referrer_status;

DROP TABLE referrals;

DROP TABLE referral_codes;

DROP INDEX ix_loyalty_ledger_expiry;

DROP INDEX ix_loyalty_ledger_order;

DROP INDEX ix_loyalty_ledger_account_created;

DROP TABLE loyalty_ledger_entries;

DROP INDEX ix_loyalty_accounts_tier;

DROP TABLE loyalty_accounts;

DROP INDEX ix_loyalty_rewards_store_active;

DROP TABLE loyalty_rewards;

DROP TABLE loyalty_program_settings;

DROP TABLE loyalty_tiers;

INSERT INTO alembic_version (version_num) VALUES ('c20261113mfa') RETURNING alembic_version.version_num;

UPDATE alembic_version SET version_num='d20261117assistantmemory' WHERE alembic_version.version_num = 'd20261120pyld';

-- Running downgrade c20261113mfa -> c20261112audit

ALTER TABLE admin_mfa_login_challenges DROP CONSTRAINT fk_admin_mfa_login_challenges_enrollment_request;

ALTER TABLE admin_mfa_login_challenges DROP COLUMN enrollment_request_id;

DROP INDEX ix_admin_mfa_enrollment_requests_subject_state;

DROP TABLE admin_mfa_enrollment_requests;

DROP INDEX ix_admin_mfa_login_challenges_user_expiry;

DROP TABLE admin_mfa_login_challenges;

DROP TABLE admin_mfa_credentials;

ALTER TABLE refresh_sessions DROP COLUMN mfa_verified;

UPDATE alembic_version SET version_num='c20261112audit' WHERE alembic_version.version_num = 'c20261113mfa';

-- Running downgrade c20261112audit -> c20261112perm

DROP FUNCTION IF EXISTS public.auth_audit_log_purge_ids(uuid[]);

DROP TRIGGER IF EXISTS trg_auth_audit_logs_no_truncate ON public.auth_audit_logs;

DROP TRIGGER IF EXISTS trg_auth_audit_logs_append_only ON public.auth_audit_logs;

DROP FUNCTION IF EXISTS public.auth_audit_log_reject_mutation();

UPDATE alembic_version SET version_num='c20261112perm' WHERE alembic_version.version_num = 'c20261112audit';

-- Running downgrade c20261112perm -> c20261111invotp

DELETE FROM alembic_version WHERE alembic_version.version_num = 'c20261112perm';

-- Running downgrade d20261117assistantmemory -> d20261116storebranch

DROP INDEX ix_assistant_memory_records_user_scope;

DROP INDEX ix_assistant_memory_records_user_id;

DROP TABLE assistant_memory_records;

DROP INDEX ix_assistant_memory_consents_user_enabled;

DROP TABLE assistant_memory_consents;

UPDATE alembic_version SET version_num='d20261116storebranch' WHERE alembic_version.version_num = 'd20261117assistantmemory';

-- Running downgrade d20261116storebranch -> d20261115ord

DROP INDEX ix_branches_store_id;

ALTER TABLE branches ADD CONSTRAINT uq_branches_store_id UNIQUE (store_id);

UPDATE alembic_version SET version_num='d20261115ord' WHERE alembic_version.version_num = 'd20261116storebranch';

-- Running downgrade d20261115ord -> d20261114zrq

DROP INDEX ix_order_events_order_created;

DROP TABLE order_events;

DROP INDEX ix_order_items_order_id;

DROP TABLE order_items;

DROP INDEX ix_orders_delivery_location_gist;

DROP INDEX ix_orders_status_created;

DROP INDEX ix_orders_store_created;

DROP INDEX ix_orders_customer_created;

DROP TABLE orders;

UPDATE alembic_version SET version_num='d20261114zrq' WHERE alembic_version.version_num = 'd20261115ord';

-- Running downgrade d20261114zrq -> d20261111src

ALTER TABLE items DROP CONSTRAINT fk_items_source_item;

ALTER TABLE branch_items DROP CONSTRAINT fk_branch_items_source_item;

ALTER TABLE menus DROP CONSTRAINT fk_menus_source_menu;

ALTER TABLE brands DROP CONSTRAINT fk_brands_source_restaurant;

ALTER TABLE stores DROP CONSTRAINT uq_stores_test_data_key;

ALTER TABLE brands DROP CONSTRAINT uq_brands_test_data_key;

ALTER TABLE branches DROP CONSTRAINT uq_branches_test_data_key;

ALTER TABLE menus DROP CONSTRAINT uq_menus_test_data_key;

ALTER TABLE categories DROP CONSTRAINT uq_categories_test_data_key;

ALTER TABLE items DROP CONSTRAINT uq_items_test_data_key;

ALTER TABLE branch_items DROP CONSTRAINT uq_branch_items_test_data_key;

ALTER TABLE branches DROP CONSTRAINT ck_branches_delivery_fee_nonnegative;

ALTER TABLE branches DROP CONSTRAINT ck_branches_delivery_radius_positive;

ALTER TABLE branches DROP CONSTRAINT ck_branches_test_retirement_scope;

ALTER TABLE branches DROP CONSTRAINT ck_branches_test_service_status;

ALTER TABLE branches DROP CONSTRAINT ck_branches_data_verification_status;

ALTER TABLE branch_items DROP COLUMN source_item_id;

ALTER TABLE branch_items DROP COLUMN test_data_key;

ALTER TABLE items DROP COLUMN source_item_id;

ALTER TABLE items DROP COLUMN test_data_key;

ALTER TABLE categories DROP COLUMN classification_source;

ALTER TABLE categories DROP COLUMN test_data_key;

ALTER TABLE menus DROP COLUMN source_menu_id;

ALTER TABLE menus DROP COLUMN test_data_key;

ALTER TABLE branches DROP COLUMN delivery_policy_source;

ALTER TABLE branches DROP COLUMN delivery_fee;

ALTER TABLE branches DROP COLUMN delivery_radius_m;

ALTER TABLE branches DROP COLUMN test_service_status;

ALTER TABLE branches DROP COLUMN location_source;

ALTER TABLE branches DROP COLUMN data_verification_status;

ALTER TABLE branches DROP COLUMN test_data_key;

ALTER TABLE branches DROP COLUMN test_data_retired;

ALTER TABLE branches DROP COLUMN is_test_data;

ALTER TABLE branches DROP COLUMN contact_label;

ALTER TABLE branches DROP COLUMN district;

ALTER TABLE branches DROP COLUMN city;

ALTER TABLE brands DROP COLUMN source_restaurant_id;

ALTER TABLE brands DROP COLUMN test_data_key;

ALTER TABLE brands DROP COLUMN is_test_data;

ALTER TABLE stores DROP COLUMN test_data_key;

UPDATE alembic_version SET version_num='d20261111src' WHERE alembic_version.version_num = 'd20261114zrq';

-- Running downgrade d20261111src -> d20261111catalog

DROP TABLE source_catalog_items;

DROP TABLE source_menus;

DROP TABLE source_restaurants;

DROP TABLE source_import_batches;

ALTER TABLE branch_opening_hours DROP CONSTRAINT ck_branch_opening_hours_verification_status;

ALTER TABLE branch_opening_hours DROP COLUMN verification_status;

ALTER TABLE branch_opening_hours DROP COLUMN source;

UPDATE alembic_version SET version_num='d20261111catalog' WHERE alembic_version.version_num = 'd20261111src';

-- Running downgrade d20261111catalog -> c20261111invotp

DROP TABLE branch_items;

DROP TABLE items;

DROP TABLE categories;

DROP TABLE menus;

DROP TABLE branch_opening_hours;

DROP INDEX ix_branches_location_gist;

DROP TABLE branches;

DROP TABLE brands;

UPDATE alembic_version SET version_num='c20261111invotp' WHERE alembic_version.version_num = 'd20261111catalog';

-- Running downgrade c20261111invotp -> c20261110auth

ALTER TABLE phone_verification_codes DROP CONSTRAINT ck_phone_verification_codes_purpose;

ALTER TABLE phone_verification_codes ADD CONSTRAINT ck_phone_verification_codes_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change'));

ALTER TABLE phone_verification_limits DROP CONSTRAINT ck_phone_verification_limits_purpose;

ALTER TABLE phone_verification_limits ADD CONSTRAINT ck_phone_verification_limits_purpose CHECK (purpose IN ('registration', 'password_reset', 'phone_change'));

UPDATE alembic_version SET version_num='c20261110auth' WHERE alembic_version.version_num = 'c20261111invotp';

-- Running downgrade c20261110auth -> 

DROP TRIGGER trg_refresh_token_history_immutable ON refresh_token_history;

DROP TRIGGER trg_account_invitation_immutable ON account_invitations;

DROP TRIGGER trg_phone_verification_code_immutable ON phone_verification_codes;

DROP FUNCTION auth_reject_terminal_update();

DROP INDEX uq_refresh_token_history_current_per_session;

DROP INDEX ix_refresh_token_history_session_issued;

DROP TABLE refresh_token_history;

DROP TABLE store_role_permissions;

DROP TABLE store_memberships;

DROP INDEX uq_refresh_sessions_active_user;

DROP TABLE refresh_sessions;

DROP INDEX uq_phone_verification_codes_unconsumed;

DROP INDEX ix_phone_verification_codes_phone_purpose_created;

DROP TABLE phone_verification_codes;

DROP INDEX ix_auth_audit_logs_subject_created;

DROP INDEX ix_auth_audit_logs_event_created;

DROP INDEX ix_auth_audit_logs_actor_created;

DROP TABLE auth_audit_logs;

DROP INDEX ix_account_invitations_phone_created;

DROP TABLE account_invitations;

DROP TABLE users;

DROP TABLE store_roles;

DROP TABLE stores;

DROP TABLE roles;

DROP TABLE phone_verification_limits;

DROP TABLE permissions;

DELETE FROM alembic_version WHERE alembic_version.version_num = 'c20261110auth';

COMMIT;

