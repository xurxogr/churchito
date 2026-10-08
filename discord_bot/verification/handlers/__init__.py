"""Verification flow handlers.

This package contains handlers for the verification flow:
- start: Verification start (request creation, DM instructions, mod message)
- mod_action: Authorization, validation and publishing shared by moderator decisions
- approval: Moderator approval (roles, DM, confirmation)
- rejection: Moderator rejection (reason selector, DM, confirmation)
- auto_reject_review: Manual review of auto-rejected requests
- dm_intake: Screenshots / Steam URL received by DM
- mod_messages: Moderation message status updates and tracker management
- mod_review: Moderation message update when screenshots arrive (auto/manual review)
- auto_processing: Automatic processing (auto-approval/rejection)
- utils: Verification-specific utilities
"""

from discord_bot.verification.handlers.approval import handle_accept
from discord_bot.verification.handlers.auto_reject_review import handle_review
from discord_bot.verification.handlers.dm_intake import handle_dm_screenshots
from discord_bot.verification.handlers.mod_action import ModActionContext, validate_mod_action
from discord_bot.verification.handlers.mod_messages import (
    build_initial_check_statuses,
    update_mod_message_cancelled,
    update_mod_message_for_manual_review,
    update_mod_message_status,
    update_tracker_message,
)
from discord_bot.verification.handlers.mod_review import update_mod_message_for_review
from discord_bot.verification.handlers.rejection import handle_reject, show_rejection_select
from discord_bot.verification.handlers.start import handle_verification_start
from discord_bot.verification.handlers.utils import get_ready_for_approval_status

__all__ = [
    # dm_intake
    "handle_dm_screenshots",
    # start
    "handle_verification_start",
    # mod_action
    "ModActionContext",
    "validate_mod_action",
    # approval
    "handle_accept",
    # rejection
    "handle_reject",
    "show_rejection_select",
    # auto_reject_review
    "handle_review",
    # mod_messages
    "build_initial_check_statuses",
    "update_mod_message_cancelled",
    "update_mod_message_for_manual_review",
    "update_mod_message_status",
    "update_tracker_message",
    # mod_review
    "update_mod_message_for_review",
    # utils
    "get_ready_for_approval_status",
]
