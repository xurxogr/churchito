"""Screenshots a verification asks for, which depend on the guild's game.

Foxhole needs the profile and the map screenshots, both read by the
verification API. Anvil needs a single screenshot and, until the API can read
Anvil, is always reviewed by hand.
"""

from discord_bot.common.enums.game import Game
from discord_bot.verification.models import VerificationRequest

SCREENSHOTS_PER_GAME: dict[Game, int] = {Game.FOXHOLE: 2, Game.ANVIL: 1}
# Without a game the cog is off; keep the Foxhole flow for requests still open
DEFAULT_SCREENSHOTS = 2
OCR_GAMES: frozenset[Game] = frozenset({Game.FOXHOLE})


def screenshots_required(game: Game) -> int:
    """How many screenshots a verification needs.

    Args:
        game (Game): Game the guild plays.

    Returns:
        int: Number of screenshots, sent together in one DM.
    """
    return SCREENSHOTS_PER_GAME.get(game, DEFAULT_SCREENSHOTS)


def has_screenshots(*, request: VerificationRequest, required: int) -> bool:
    """Whether the request already stores every required screenshot.

    Args:
        request (VerificationRequest): Verification request.
        required (int): Screenshots the guild's game needs.

    Returns:
        bool: True when the first screenshot, and the second if needed, are stored.
    """
    if not request.screenshot_1_url:
        return False
    return required < 2 or bool(request.screenshot_2_url)


def uses_ocr(game: Game) -> bool:
    """Whether the verification API can read the game's screenshots.

    Args:
        game (Game): Game the guild plays.

    Returns:
        bool: True for the games the API understands.
    """
    return game in OCR_GAMES
