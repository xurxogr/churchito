"""Pure decisions of the text tracker: which messages count, under which tags, and when.

A message in a tracked text channel is worth a fixed number of minutes, at
most once per member and tag every cooldown, so the time spent writing adds
to the same tags as voice without rewarding spam.
"""

from datetime import datetime, timedelta

import discord

# Ordinary messages and replies; joins, pins and other system messages don't count
COUNTED_MESSAGE_TYPES = frozenset({discord.MessageType.default, discord.MessageType.reply})


def counts_as_activity(message: discord.Message) -> bool:
    """Whether a message can earn activity: written by a member in a guild.

    Args:
        message (discord.Message): Message received

    Returns:
        bool: False for bots, webhooks, direct messages and system messages
    """
    return (
        message.guild is not None
        and not message.author.bot
        and message.webhook_id is None
        and message.type in COUNTED_MESSAGE_TYPES
    )


def tracked_channel_id(channel: discord.abc.Messageable) -> int | None:
    """Channel a message counts for: its own, or the parent channel of a thread.

    Args:
        channel (discord.abc.Messageable): Channel the message was sent in

    Returns:
        int | None: Channel ID to look up, None when it has none
    """
    if isinstance(channel, discord.Thread):
        return channel.parent_id
    return getattr(channel, "id", None)


def tags_due(
    *,
    tags: frozenset[str],
    last_credits: dict[str, datetime],
    voice_tags: frozenset[str],
    now: datetime,
    cooldown: timedelta,
) -> frozenset[str]:
    """Tags a new message earns minutes under.

    A tag pays out once per cooldown, and not at all while the member is
    already counting in voice under it.

    Args:
        tags (frozenset[str]): Tags of the channel the message was sent in
        last_credits (dict[str, datetime]): Last credit per tag for the member
        voice_tags (frozenset[str]): Tags the member is counting under in voice
        now (datetime): Instant of the message
        cooldown (timedelta): Time between two credits of the same tag

    Returns:
        frozenset[str]: Tags to credit
    """
    return frozenset(
        tag
        for tag in tags - voice_tags
        if tag not in last_credits or now - last_credits[tag] >= cooldown
    )
