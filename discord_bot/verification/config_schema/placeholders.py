"""Placeholders of the verification templates that only some games fill."""

from discord_bot.common.enums.game import Game

# Anvil has no shards, so the shard placeholders would always render empty there
SHARD_PLACEHOLDER_GAMES: dict[str, frozenset[Game]] = {
    placeholder: frozenset({Game.FOXHOLE})
    for placeholder in ("shard", "expected_shard", "shard_status")
}
