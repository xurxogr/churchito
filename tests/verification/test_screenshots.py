"""Tests for the screenshots each game asks for."""

from unittest.mock import MagicMock

import pytest

from discord_bot.common.enums.game import Game
from discord_bot.verification.screenshots import (
    has_screenshots,
    screenshots_required,
    uses_ocr,
)


def _request(screenshot_1: str | None, screenshot_2: str | None) -> MagicMock:
    """Build a request mock with the given screenshot URLs."""
    request = MagicMock()
    request.screenshot_1_url = screenshot_1
    request.screenshot_2_url = screenshot_2
    return request


class TestScreenshotsRequired:
    """Foxhole needs the profile and the map; Anvil a single screenshot."""

    @pytest.mark.parametrize(
        ("game", "count"), [(Game.FOXHOLE, 2), (Game.ANVIL, 1), (Game.NONE, 2)]
    )
    def test_count_per_game(self, game: Game, count: int) -> None:
        """Without a game the Foxhole flow is kept."""
        assert screenshots_required(game) == count


class TestHasScreenshots:
    """Whether a request already stores every screenshot required."""

    @pytest.mark.parametrize(
        ("urls", "required", "expected"),
        [
            (("a", "b"), 2, True),
            (("a", None), 2, False),
            ((None, None), 2, False),
            (("a", None), 1, True),
            ((None, None), 1, False),
        ],
    )
    def test_counts_the_stored_urls(
        self, urls: tuple[str | None, str | None], required: int, expected: bool
    ) -> None:
        """The first screenshot is always needed, the second only when two are required."""
        request = _request(*urls)

        assert has_screenshots(request=request, required=required) is expected


class TestUsesOcr:
    """The verification API only reads Foxhole screenshots."""

    @pytest.mark.parametrize(
        ("game", "expected"), [(Game.FOXHOLE, True), (Game.ANVIL, False), (Game.NONE, False)]
    )
    def test_only_foxhole(self, game: Game, expected: bool) -> None:
        """Other games go straight to manual review."""
        assert uses_ocr(game) is expected
