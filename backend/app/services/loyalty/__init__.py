"""Loyalty domain package."""

from app.services.loyalty.service import (
    account_response,
    adjust_points,
    attribute_referral,
    create_reward,
    earn_for_order,
    expire_points,
    get_or_create_referral_code,
    list_rewards,
    loyalty_history,
    open_admin_review_for_order,
    qualify_referral,
    redeem_for_order,
    redeem_reward_for_order,
    referral_list,
    reverse_for_order,
)

__all__ = [
    "account_response",
    "adjust_points",
    "attribute_referral",
    "create_reward",
    "earn_for_order",
    "expire_points",
    "get_or_create_referral_code",
    "list_rewards",
    "loyalty_history",
    "open_admin_review_for_order",
    "qualify_referral",
    "redeem_for_order",
    "redeem_reward_for_order",
    "referral_list",
    "reverse_for_order",
]
