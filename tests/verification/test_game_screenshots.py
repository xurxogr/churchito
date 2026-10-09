"""Tests for the screenshots a verification asks for, per game."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from discord_bot.bot import DiscordBot
from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.database import DatabaseService
from discord_bot.verification.cog import VerificationCog
from discord_bot.verification.enums import VerificationStatus, VerificationType
from discord_bot.verification.service import VerificationService

GUILD_ID = 123
USER_ID = 456
CDN = "https://cdn.discordapp.com/attachments/123/456"


@pytest.fixture
def mock_discord_bot(test_database: DatabaseService) -> MagicMock:
    """Bot mock with a real database and the verification API configured."""
    bot = MagicMock(spec=DiscordBot)
    bot.database = test_database
    bot.guilds = []
    bot.add_view = MagicMock()
    bot.wait_until_ready = AsyncMock()
    bot.event_bus = MagicMock()
    guild = MagicMock(spec=discord.Guild)
    guild.id = GUILD_ID
    guild.name = "Test Guild"
    guild.get_channel = MagicMock(return_value=None)
    bot.get_guild = MagicMock(return_value=guild)
    bot.settings = MagicMock()
    bot.settings.verification = MagicMock()
    bot.settings.verification.api_url = "https://ocr.example"
    bot.settings.verification.api_key = ""
    bot.settings.verification.api_timeout = 30
    return bot


@pytest.fixture
def verification_cog(mock_discord_bot: MagicMock) -> VerificationCog:
    """Enabled verification cog."""
    cog = VerificationCog(mock_discord_bot)
    object.__setattr__(cog, "_is_cog_enabled", AsyncMock(return_value=True))
    return cog


async def _set_game(db: DatabaseService, game: Game) -> None:
    """Store the game the guild plays."""
    async with db.session() as session:
        await ConfigService(session).set_value(
            guild_id=GUILD_ID, cog_name=BOT_COG_NAME, key=GAME_KEY, value=game.value
        )
        await session.commit()


async def _pending_request(cog: VerificationCog, db: DatabaseService) -> str:
    """Create a request awaiting screenshots and route the user's DMs to it."""
    async with db.session() as session:
        request = await VerificationService(session).create_request(
            guild_id=GUILD_ID,
            user_id=USER_ID,
            username="TestUser",
            guild_name="Test Guild",
            verification_type=VerificationType.REGULAR,
        )
        await session.commit()
    cog._pending_dm_verifications[USER_ID] = (GUILD_ID, request.id)
    return request.public_id


def _dm(image_count: int) -> MagicMock:
    """A DM carrying the given number of PNG screenshots."""
    message = MagicMock(spec=discord.Message)
    message.guild = None
    message.content = ""
    message.author = MagicMock()
    message.author.bot = False
    message.author.id = USER_ID
    message.author.name = "TestUser"
    message.channel = MagicMock()
    message.channel.send = AsyncMock()
    attachments = []
    for index in range(image_count):
        attachment = MagicMock()
        attachment.content_type = "image/png"
        attachment.size = 1024
        attachment.url = f"{CDN}/{index + 1}.png"
        attachments.append(attachment)
    message.attachments = attachments
    return message


async def _send(cog: VerificationCog, message: MagicMock, config: dict[str, Any]) -> AsyncMock:
    """Deliver the DM with the API patched; returns the API mock."""
    api = AsyncMock()
    with (
        patch.object(cog, "_get_all_config", new=AsyncMock(return_value=config)),
        patch("discord_bot.verification.handlers.dm_intake.call_verification_api", new=api),
    ):
        await cog.on_message(message)
    return api


async def _stored(db: DatabaseService, public_id: str) -> Any:
    """Reload the request."""
    async with db.session() as session:
        return await VerificationService(session).get_by_public_id(public_id)


class TestAnvilSingleScreenshot:
    """Anvil verifications take one screenshot and skip the OCR."""

    async def test_one_screenshot_completes_without_the_api(
        self, verification_cog: VerificationCog, test_database: DatabaseService
    ) -> None:
        """The request goes to manual review with only the first screenshot."""
        await _set_game(test_database, Game.ANVIL)
        public_id = await _pending_request(verification_cog, test_database)

        api = await _send(verification_cog, _dm(1), {"screenshots_received_message": "Thanks"})

        request = await _stored(test_database, public_id)
        assert request.status == VerificationStatus.PENDING_REVIEW
        assert request.screenshot_1_url == f"{CDN}/1.png"
        assert request.screenshot_2_url is None
        api.assert_not_called()

    async def test_two_screenshots_are_rejected(
        self, verification_cog: VerificationCog, test_database: DatabaseService
    ) -> None:
        """Sending the Foxhole pair on Anvil asks again, naming the count."""
        await _set_game(test_database, Game.ANVIL)
        public_id = await _pending_request(verification_cog, test_database)
        message = _dm(2)

        await _send(
            verification_cog,
            message,
            {"wrong_images_message": "Send exactly {screenshot_count}"},
        )

        request = await _stored(test_database, public_id)
        assert request.status == VerificationStatus.PENDING_SCREENSHOTS
        message.channel.send.assert_awaited_once_with(content="Send exactly 1")


class TestFoxholeTwoScreenshots:
    """Foxhole keeps asking for the pair and reading it with the OCR."""

    async def test_one_screenshot_is_rejected(
        self, verification_cog: VerificationCog, test_database: DatabaseService
    ) -> None:
        """A single screenshot is not enough."""
        await _set_game(test_database, Game.FOXHOLE)
        public_id = await _pending_request(verification_cog, test_database)
        message = _dm(1)

        await _send(
            verification_cog,
            message,
            {"wrong_images_message": "Send exactly {screenshot_count}"},
        )

        request = await _stored(test_database, public_id)
        assert request.status == VerificationStatus.PENDING_SCREENSHOTS
        message.channel.send.assert_awaited_once_with(content="Send exactly 2")

    async def test_two_screenshots_go_through_the_api(
        self, verification_cog: VerificationCog, test_database: DatabaseService
    ) -> None:
        """The pair is stored and sent to the OCR."""
        await _set_game(test_database, Game.FOXHOLE)
        public_id = await _pending_request(verification_cog, test_database)

        api = await _send(verification_cog, _dm(2), {"screenshots_received_message": "Thanks"})

        request = await _stored(test_database, public_id)
        assert request.status == VerificationStatus.PENDING_REVIEW
        api.assert_awaited_once()
        assert api.await_args.kwargs["image2_url"] == f"{CDN}/2.png"


class TestInstructionsNameTheCount:
    """The DM instructions can say how many screenshots to send."""

    @pytest.mark.parametrize(("game", "count"), [(Game.FOXHOLE, "2"), (Game.ANVIL, "1")])
    async def test_screenshot_count_placeholder(
        self,
        verification_cog: VerificationCog,
        test_database: DatabaseService,
        game: Game,
        count: str,
    ) -> None:
        """The instructions DM fills {screenshot_count} from the guild's game."""
        await _set_game(test_database, game)
        mod_channel = MagicMock(spec=discord.TextChannel)
        mod_channel.send = AsyncMock(return_value=MagicMock(id=999))
        guild = MagicMock(spec=discord.Guild)
        guild.id = GUILD_ID
        guild.name = "Test Guild"
        guild.get_channel = MagicMock(return_value=mod_channel)
        user = MagicMock(spec=discord.User)
        user.id = USER_ID
        user.name = "NewUser"
        user.mention = f"<@{USER_ID}>"
        user.send = AsyncMock()
        interaction = MagicMock(spec=discord.Interaction)
        interaction.guild = guild
        interaction.user = user
        interaction.response = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup = MagicMock()
        interaction.followup.send = AsyncMock()
        config = {
            "dm_instructions_message": "Send {screenshot_count} screenshots",
            "verification_started_message": "Started",
            "mod_notification_channel": 888,
        }

        with patch.object(verification_cog, "_get_all_config", new=AsyncMock(return_value=config)):
            await verification_cog.handle_verification_start(
                interaction=interaction, verification_type=VerificationType.REGULAR
            )

        user.send.assert_awaited_once_with(content=f"Send {count} screenshots")
