"""Readers of the purge guild configuration.

Pure functions over the configuration dictionary (plus the cog's test-mode
decision where it matters), shared by the command, moderation and messaging
modules.
"""

from typing import Any

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeType

# Outside test mode a purge always needs at least this many authorizations
MIN_REQUIRED_REACTIONS = 2


def get_available_purge_types(config: dict[str, Any]) -> dict[str, bool]:
    """Check which purge types have complete configuration.

    Args:
        config (dict[str, Any]): Cog configuration.

    Returns:
        dict[str, bool]: Availability per type ("war" and "global").
    """
    result: dict[str, bool] = {"war": False, "global": False}

    # Required channels (common to all types)
    has_channels = bool(config.get(ConfigKey.MOD_CHANNEL) and config.get(ConfigKey.USER_CHANNEL))
    if not has_channels:
        return result

    if config.get(ConfigKey.WAR_ADMIN_ROLES) and config.get(ConfigKey.WAR_AFFECTED_ROLES):
        result["war"] = True

    if config.get(ConfigKey.GLOBAL_ADMIN_ROLES):
        result["global"] = True

    return result


def get_required_reactions(*, cog: PurgeCogHandlers, config: dict[str, Any]) -> int:
    """Get the number of required authorizations (or cancellation votes).

    In test mode the configured value is respected; otherwise the minimum
    is ``MIN_REQUIRED_REACTIONS``.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        config (dict[str, Any]): Cog configuration.

    Returns:
        int: Number of required reactions.
    """
    required: int = config.get(ConfigKey.MOD_REQUIRED_REACTIONS, MIN_REQUIRED_REACTIONS)
    if not cog._is_test_mode_enabled(config) and required < MIN_REQUIRED_REACTIONS:
        return MIN_REQUIRED_REACTIONS
    return required


def get_purge_display_name(*, config: dict[str, Any], purge_type: PurgeType) -> str:
    """Get the display name for a purge type.

    Args:
        config (dict[str, Any]): Cog configuration.
        purge_type (PurgeType): Purge type.

    Returns:
        str: Display name.
    """
    if purge_type == PurgeType.GLOBAL:
        global_name: str = config.get(ConfigKey.GLOBAL_DISPLAY_NAME, "Global purge")
        return global_name
    war_name: str = config.get(ConfigKey.WAR_DISPLAY_NAME, "War end purge")
    return war_name


def get_admin_roles_for_purge(*, config: dict[str, Any], purge_type: PurgeType) -> list[int]:
    """Get the roles allowed to start, authorize and cancel a purge type.

    Args:
        config (dict[str, Any]): Cog configuration.
        purge_type (PurgeType): Purge type.

    Returns:
        list[int]: Admin role IDs.
    """
    if purge_type == PurgeType.GLOBAL:
        global_roles: list[int] = config.get(ConfigKey.GLOBAL_ADMIN_ROLES, [])
        return global_roles
    # WAR_END and other types use WAR_ADMIN_ROLES
    war_roles: list[int] = config.get(ConfigKey.WAR_ADMIN_ROLES, [])
    return war_roles


def build_config_snapshot(
    *, cog: PurgeCogHandlers, config: dict[str, Any], purge_type: PurgeType
) -> dict[str, Any]:
    """Build the configuration snapshot stored with a purge record.

    The snapshot freezes the roles the execution will use, so later config
    edits do not change a purge that was already announced.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        config (dict[str, Any]): Cog configuration.
        purge_type (PurgeType): Purge type.

    Returns:
        dict[str, Any]: Configuration snapshot.
    """
    common = {
        "reaction_role": config.get(ConfigKey.USER_REACTION_ROLE),
        "required_reactions": config.get(ConfigKey.MOD_REQUIRED_REACTIONS, MIN_REQUIRED_REACTIONS),
        "test_mode": cog._is_test_mode_enabled(config),
    }

    if purge_type == PurgeType.GLOBAL:
        return {
            **common,
            "excluded_roles": config.get(ConfigKey.GLOBAL_EXCLUDED_ROLES, []),
            "roles_to_remove": config.get(ConfigKey.GLOBAL_ROLES_TO_REMOVE, []),
            "roles_to_add": config.get(ConfigKey.GLOBAL_ROLES_TO_ADD, []),
        }

    # WAR_END
    return {
        **common,
        "affected_roles": config.get(ConfigKey.WAR_AFFECTED_ROLES, []),
        "roles_to_remove": config.get(ConfigKey.WAR_ROLES_TO_REMOVE, []),
        "roles_to_add": config.get(ConfigKey.WAR_ROLES_TO_ADD, []),
        "global_roles_to_remove": config.get(ConfigKey.WAR_GLOBAL_ROLES_TO_REMOVE, []),
        "promotions": config.get(ConfigKey.WAR_PROMOTIONS, []),
        "default_promotion": config.get(ConfigKey.WAR_DEFAULT_PROMOTION),
    }
