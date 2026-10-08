"""Welcome card rendering and posting for members reaching a required role set.

Renders a member's name onto a guild-provided template image and posts it to
a configured channel once the member holds every required role. Everything
here is best-effort: any failure is logged and swallowed so it can never
block or break the caller (e.g. a role-update event).
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
from functools import lru_cache
from typing import Any
from urllib.parse import urljoin

import discord
import httpx
from PIL import Image, ImageDraw, ImageFont

from discord_bot.common.utils.shared_http_client import SharedAsyncClient
from discord_bot.common.utils.ttl_cache import TTLCache
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.formatters import format_message
from discord_bot.verification.handlers.template_url import resolve_public_url
from discord_bot.verification.models import VerificationRequest

logger = logging.getLogger(__name__)

# Template images rarely change and are re-used for every card in a guild, so
# keep the downloaded bytes for a while instead of fetching per card. Admins
# who replace the image behind the same URL see the change once this expires.
TEMPLATE_CACHE_TTL_SECONDS = 600.0
TEMPLATE_FETCH_TIMEOUT_SECONDS = 10.0
# Redirects are followed by hand so every hop is checked against private
# networks (an image host redirecting to 169.254.169.254 must be refused)
MAX_TEMPLATE_REDIRECTS = 3

_template_cache: TTLCache[str, bytes | None] = TTLCache(ttl_seconds=TEMPLATE_CACHE_TTL_SECONDS)
_template_client = SharedAsyncClient(timeout=TEMPLATE_FETCH_TIMEOUT_SECONDS, follow_redirects=False)

# Name source choices (stored in config as plain strings)
NAME_SOURCE_IN_GAME = "in_game"
NAME_SOURCE_DISPLAY = "display"
NAME_SOURCE_USERNAME = "username"

# Safety limits (template images are fetched from an admin-supplied URL)
MAX_IMAGE_BYTES = 8 * 1024 * 1024
# 16 Mpx decodes to 64 MB of RGBA; far above any sensible card and well below
# what a hostile template could make the worker thread allocate at 6000x6000
MAX_IMAGE_PIXELS = 4000 * 4000

# Rendering bounds
MAX_NAME_LENGTH = 100
DEFAULT_MAX_FONT_SIZE = 120
MIN_FONT_SIZE = 8
DEFAULT_COLOR = (0, 0, 0)
OUTPUT_FILENAME = "welcome.png"

# Bundled with Pillow; covers Latin text including accents (e.g. "Lázaro").
_FONT_NAME = "DejaVuSans.ttf"

_CONTROL_CHARS = re.compile(r"\s+")

# Bound concurrent Pillow renders: each one holds a full RGBA copy of the
# template in memory, so a burst of role completions must not stack them
_RENDER_SEMAPHORE = asyncio.Semaphore(2)


def resolve_card_name(
    *,
    request: VerificationRequest | None,
    member: discord.Member | None,
    name_source: str,
) -> str:
    """Pick the name to write on the card.

    Three sources are supported:
        - "in_game" (default): the OCR Foxhole name from the verification
          screenshot (``player_info["name"]``), falling back to the request's
          Discord username, and to the member's display name if there is no
          associated verification request at all.
        - "display": the member's server display name (nick / global / username).
        - "username": the raw Discord username (@handle, lowercase).

    Args:
        request (VerificationRequest | None): Verification request, if one
            triggered the card. None when the trigger was a plain role update.
        member (discord.Member | None): Member the card is for, if still in the guild.
        name_source (str): One of "in_game", "display" or "username".

    Returns:
        str: The chosen, sanitized name.
    """
    if name_source == NAME_SOURCE_DISPLAY and member is not None:
        return sanitize_name(member.display_name)
    if name_source == NAME_SOURCE_USERNAME:
        if request is not None:
            return sanitize_name(request.username)
        return sanitize_name(member.name) if member is not None else ""
    # Default / "in_game": OCR Foxhole name, falling back to the request's
    # username, then to the member's display name.
    in_game = _in_game_name(request) if request is not None else None
    if in_game:
        return sanitize_name(in_game)
    if request is not None:
        return sanitize_name(request.username)
    if member is not None:
        return sanitize_name(member.display_name)
    return ""


def _in_game_name(request: VerificationRequest | None) -> str | None:
    """Read the OCR-extracted in-game name from the request, if present.

    Args:
        request (VerificationRequest | None): Verification request.

    Returns:
        str | None: The in-game name, or None if no usable OCR data exists.
    """
    info = getattr(request, "player_info", None)
    if isinstance(info, dict):
        name = info.get("name")
        if isinstance(name, str) and name.strip():
            return name
    return None


def should_trigger_welcome_card(
    *,
    before_role_ids: set[int],
    after_role_ids: set[int],
    required_role_ids: list[int],
) -> bool:
    """Decide whether a role change just completed the required role set.

    Fires only on the transition into holding every required role: the
    member must not have held them all before the change, and must hold
    them all after it. This prevents re-posting on every later role change
    once the set is already complete, and ignores role changes that leave
    the set incomplete either way.

    Args:
        before_role_ids (set[int]): Role IDs the member held before the change.
        after_role_ids (set[int]): Role IDs the member holds after the change.
        required_role_ids (list[int]): Configured required role IDs.

    Returns:
        bool: True if the welcome card should be posted.
    """
    if not required_role_ids:
        return False
    required = set(required_role_ids)
    had_all_before = required.issubset(before_role_ids)
    has_all_after = required.issubset(after_role_ids)
    return has_all_after and not had_all_before


def build_card_message(
    *,
    template: str | None,
    request: VerificationRequest | None,
    member: discord.Member | None,
    name: str,
    server_name: str,
) -> str | None:
    """Format the optional text posted alongside the welcome card.

    Supported placeholders: {user_mention}, {username}, {display_name}, {name}
    (the name drawn on the card) and {server_name}.

    Args:
        template (str | None): Message template from config.
        request (VerificationRequest | None): Associated verification request, if any.
        member (discord.Member | None): Member the card is for, if still present.
        name (str): The resolved name drawn on the card.
        server_name (str): Guild name.

    Returns:
        str | None: The formatted message, or None when there is nothing to post.
    """
    if not template:
        return None
    user_id = member.id if member is not None else getattr(request, "user_id", None)
    username = request.username if request is not None else getattr(member, "name", "")
    display_name = member.display_name if member is not None else username
    content = format_message(
        template=template,
        user_mention=f"<@{user_id}>",
        username=username,
        display_name=display_name,
        name=name,
        server_name=server_name,
    )
    return content or None


def sanitize_name(name: str) -> str:
    """Collapse whitespace and clamp the name length.

    Args:
        name (str): Raw name.

    Returns:
        str: Cleaned name safe to draw.
    """
    cleaned = _CONTROL_CHARS.sub(" ", name).strip()
    return cleaned[:MAX_NAME_LENGTH]


def parse_box(config: dict[str, Any]) -> tuple[int, int, int, int] | None:
    """Read and validate the text box coordinates from config.

    Args:
        config (dict[str, Any]): Cog configuration.

    Returns:
        tuple[int, int, int, int] | None: (x1, y1, x2, y2), or None if invalid.
    """
    x1 = config.get(ConfigKey.WELCOME_CARD_BOX_X1)
    y1 = config.get(ConfigKey.WELCOME_CARD_BOX_Y1)
    x2 = config.get(ConfigKey.WELCOME_CARD_BOX_X2)
    y2 = config.get(ConfigKey.WELCOME_CARD_BOX_Y2)

    if (
        not isinstance(x1, int)
        or not isinstance(y1, int)
        or not isinstance(x2, int)
        or not isinstance(y2, int)
    ):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def parse_color(value: str | None) -> tuple[int, int, int]:
    """Parse a hex color into an RGB tuple, defaulting to black.

    Args:
        value (str | None): Hex color (#RRGGBB or RRGGBB).

    Returns:
        tuple[int, int, int]: RGB tuple.
    """
    if not value:
        return DEFAULT_COLOR
    hex_color = value.strip().lstrip("#")
    if len(hex_color) != 6:
        return DEFAULT_COLOR
    try:
        return (
            int(hex_color[0:2], 16),
            int(hex_color[2:4], 16),
            int(hex_color[4:6], 16),
        )
    except ValueError:
        return DEFAULT_COLOR


@lru_cache(maxsize=64)
def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load the rendering font at the requested size, caching per size.

    Args:
        size (int): Font size in points.

    Returns:
        ImageFont.FreeTypeFont | ImageFont.ImageFont: Loaded font.
    """
    try:
        return ImageFont.truetype(_FONT_NAME, size=size)
    except OSError:
        # Fallback: scalable default font (Pillow >= 10.1).
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    box_width: int,
    box_height: int,
    max_font_size: int,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Find the largest font size whose text fits inside the box.

    Args:
        draw (ImageDraw.ImageDraw): Drawing context for measuring.
        text (str): Text to render.
        box_width (int): Available width in pixels.
        box_height (int): Available height in pixels.
        max_font_size (int): Upper bound for the font size.

    Returns:
        ImageFont.FreeTypeFont | ImageFont.ImageFont: Best-fitting font.
    """
    size = max(max_font_size, MIN_FONT_SIZE)
    font = _load_font(size)
    while size > MIN_FONT_SIZE:
        font = _load_font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text or " ", font=font)
        if (right - left) <= box_width and (bottom - top) <= box_height:
            break
        size -= 2
    return font


def render_welcome_card(
    *,
    template_bytes: bytes,
    name: str,
    box: tuple[int, int, int, int],
    color: tuple[int, int, int] = DEFAULT_COLOR,
    max_font_size: int = DEFAULT_MAX_FONT_SIZE,
) -> bytes:
    """Render the name centered inside the box on the template image.

    Args:
        template_bytes (bytes): Source template image bytes.
        name (str): Name to draw.
        box (tuple[int, int, int, int]): Text rectangle (x1, y1, x2, y2).
        color (tuple[int, int, int]): Text RGB color.
        max_font_size (int): Maximum font size; shrinks to fit.

    Returns:
        bytes: PNG-encoded rendered image.

    Raises:
        ValueError: If the template exceeds the pixel safety limit.
    """
    with Image.open(io.BytesIO(template_bytes)) as source:
        # Explicit pixel check instead of mutating Pillow's global
        # Image.MAX_IMAGE_PIXELS, which would affect the whole process
        total_pixels = source.width * source.height
        if total_pixels > MAX_IMAGE_PIXELS:
            raise ValueError(f"Template has {total_pixels} pixels (limit {MAX_IMAGE_PIXELS})")
        image = source.convert("RGBA")

    with image:
        draw = ImageDraw.Draw(image)
        x1, y1, x2, y2 = box
        box_width = x2 - x1
        box_height = y2 - y1

        font = _fit_font(
            draw=draw,
            text=name,
            box_width=box_width,
            box_height=box_height,
            max_font_size=max_font_size,
        )

        # Center the text within the box using its measured bounding box.
        left, top, right, bottom = draw.textbbox((0, 0), name or " ", font=font)
        text_width = right - left
        text_height = bottom - top
        pos_x = x1 + (box_width - text_width) / 2 - left
        pos_y = y1 + (box_height - text_height) / 2 - top
        if name:
            draw.text((pos_x, pos_y), name, font=font, fill=color)

        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def get_template_client() -> httpx.AsyncClient:
    """Return the shared HTTP client used to download templates, creating it on first use.

    Returns:
        httpx.AsyncClient: Shared client with a reusable connection pool.
    """
    return _template_client.client()


async def close_template_client() -> None:
    """Close the shared template HTTP client, if one was created."""
    await _template_client.aclose()


def clear_template_cache() -> None:
    """Drop every cached template image."""
    _template_cache.clear()


async def _download_template(url: str, client: httpx.AsyncClient) -> bytes | None:
    """Download a template image, following a few redirects and checking every hop.

    Args:
        url (str): Template URL.
        client (httpx.AsyncClient): HTTP client used for the request.

    Returns:
        bytes | None: Image bytes, or None on any failure.
    """
    current = url
    try:
        for _ in range(MAX_TEMPLATE_REDIRECTS + 1):
            problem = await resolve_public_url(current)
            if problem:
                logger.warning(f"Welcome card template refused: {problem} ({current})")
                return None
            redirect_to, content = await _request_template(url=current, client=client)
            if redirect_to is None:
                return content
            current = redirect_to
    except Exception as exc:
        logger.warning(f"Failed to fetch welcome card template {url}: {exc}")
        return None
    logger.warning(f"Welcome card template redirected too many times: {url}")
    return None


async def _request_template(
    *, url: str, client: httpx.AsyncClient
) -> tuple[str | None, bytes | None]:
    """Perform one request, giving up as soon as the body exceeds the size limit.

    Args:
        url (str): URL to request.
        client (httpx.AsyncClient): HTTP client used for the request.

    Returns:
        tuple[str | None, bytes | None]: (redirect target, image bytes). The
            target is set on a redirect; otherwise the bytes, or None on failure.
    """
    async with client.stream("GET", url) as response:
        if response.is_redirect:
            return urljoin(url, response.headers["location"]), None
        if response.status_code != 200:
            logger.warning(f"Welcome card template fetch returned {response.status_code}: {url}")
            return None, None
        # The admin controls this URL: refuse an oversized body from the
        # headers when possible and stop reading as soon as it grows past
        # the limit instead of buffering the whole thing in memory first
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
            logger.warning(f"Welcome card template too large ({declared} bytes): {url}")
            return None, None
        return None, await _read_up_to_limit(response=response, url=url)


async def _read_up_to_limit(response: httpx.Response, url: str) -> bytes | None:
    """Read a streamed response body, aborting once it exceeds MAX_IMAGE_BYTES.

    Args:
        response (httpx.Response): Streaming response to consume.
        url (str): Template URL, for logging.

    Returns:
        bytes | None: The full body, or None when it is too large.
    """
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > MAX_IMAGE_BYTES:
            logger.warning(f"Welcome card template too large (>{MAX_IMAGE_BYTES} bytes): {url}")
            return None
        chunks.append(chunk)
    return b"".join(chunks)


async def fetch_template(
    *,
    url: str,
    client: httpx.AsyncClient | None = None,
) -> bytes | None:
    """Return a template image, downloading it unless a fresh copy is cached.

    Successful downloads are cached per URL for TEMPLATE_CACHE_TTL_SECONDS;
    failures are not cached so the next card retries.

    Args:
        url (str): Template image URL.
        client (httpx.AsyncClient | None): Optional client (for testing); defaults
            to the shared client.

    Returns:
        bytes | None: Image bytes, or None on any failure.
    """
    http = client or get_template_client()
    content = await _template_cache.get_or_load(
        key=url, loader=lambda: _download_template(url=url, client=http)
    )
    if content is None:
        _template_cache.invalidate(url)
    return content


async def post_welcome_card(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    member: discord.Member | None,
    request: VerificationRequest | None = None,
) -> None:
    """Render and post the welcome card for a member holding the required roles.

    Called once a member's roles complete the configured required-role set.
    Best-effort: any misconfiguration or failure is logged and swallowed so
    the caller (a role-update event) is never affected.

    Args:
        guild (discord.Guild): Guild where the role change happened.
        config (dict[str, Any]): Cog configuration.
        member (discord.Member | None): Member the card is for, if still present.
        request (VerificationRequest | None): Associated verification request,
            used to source the in-game/username name when available.
    """
    try:
        if not config.get(ConfigKey.WELCOME_CARD_ENABLED):
            return

        channel_id = config.get(ConfigKey.WELCOME_CARD_CHANNEL)
        template_url = config.get(ConfigKey.WELCOME_CARD_TEMPLATE_URL)
        box = parse_box(config)
        if not channel_id or not template_url or box is None:
            logger.debug(f"[{guild.name}] Welcome card enabled but not fully configured")
            return

        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            logger.warning(f"[{guild.name}] Welcome card channel {channel_id} not found")
            return

        template_bytes = await fetch_template(url=template_url)
        if template_bytes is None:
            return

        name_source = config.get(ConfigKey.WELCOME_CARD_NAME_SOURCE) or NAME_SOURCE_IN_GAME
        name = resolve_card_name(request=request, member=member, name_source=name_source)
        color = parse_color(config.get(ConfigKey.WELCOME_CARD_FONT_COLOR))
        max_font_size = config.get(ConfigKey.WELCOME_CARD_MAX_FONT_SIZE) or DEFAULT_MAX_FONT_SIZE

        # Pillow is synchronous and CPU-bound; keep the event loop responsive
        # while bounding how many renders can hold images in memory at once.
        async with _RENDER_SEMAPHORE:
            image_bytes = await asyncio.to_thread(
                render_welcome_card,
                template_bytes=template_bytes,
                name=name,
                box=box,
                color=color,
                max_font_size=max_font_size,
            )

        content = build_card_message(
            template=config.get(ConfigKey.WELCOME_CARD_MESSAGE),
            request=request,
            member=member,
            name=name,
            server_name=guild.name,
        )

        file = discord.File(io.BytesIO(image_bytes), filename=OUTPUT_FILENAME)
        await channel.send(content=content, file=file)
    except Exception as exc:
        logger.exception(f"[{guild.name}] Failed to post welcome card: {exc}")
