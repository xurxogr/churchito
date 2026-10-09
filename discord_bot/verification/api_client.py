"""Client for external verification API."""

import asyncio
import logging
import time

import httpx

from discord_bot.common.utils.shared_http_client import SharedAsyncClient
from discord_bot.verification.models import (
    VerificationAPIResponse,
    VerificationAPIResult,
    WarSyncResult,
)

logger = logging.getLogger(__name__)

# Screenshots above this size are rejected before reaching the OCR API
MAX_IMAGE_BYTES = 25 * 1024 * 1024

# Bound concurrent verifications: each one buffers two screenshots plus the
# multipart body, so a burst must not stack them all in memory at once
_API_SEMAPHORE = asyncio.Semaphore(2)

_shared_client = SharedAsyncClient()


def _get_client() -> httpx.AsyncClient:
    """Return the shared HTTP client, creating it on first use.

    Returns:
        httpx.AsyncClient: Shared client with a reusable connection pool.
    """
    return _shared_client.client()


async def close_client() -> None:
    """Close the shared HTTP client, if one was created."""
    await _shared_client.aclose()


async def _download_screenshot(
    client: httpx.AsyncClient,
    url: str,
    label: str,
    timeout_seconds: int,
) -> bytes | VerificationAPIResult:
    """Download one screenshot, aborting as soon as it exceeds the size cap.

    Streaming keeps an oversized body from being buffered whole in memory:
    the declared length is refused from the headers when possible and the
    read stops at the limit otherwise.

    Args:
        client (httpx.AsyncClient): Shared HTTP client.
        url (str): Image URL (Discord CDN).
        label (str): Image label for error messages (e.g., "image 1").
        timeout_seconds (int): Timeout in seconds.

    Returns:
        bytes | VerificationAPIResult: Image bytes, or the failure result to return.
    """
    async with client.stream("GET", url, timeout=timeout_seconds) as response:
        if response.status_code != 200:
            return VerificationAPIResult(
                success=False,
                status_code=response.status_code,
                error_message=f"Failed to download {label}",
            )

        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
            return VerificationAPIResult(
                success=False,
                status_code=0,
                error_message=f"{label.capitalize()} too large ({declared} bytes)",
            )

        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                return VerificationAPIResult(
                    success=False,
                    status_code=0,
                    error_message=f"{label.capitalize()} too large (>{MAX_IMAGE_BYTES} bytes)",
                )
            chunks.append(chunk)
        return b"".join(chunks)


async def call_verification_api(
    url: str,
    api_key: str | None,
    image1_url: str,
    image2_url: str,
    timeout_seconds: int = 30,
    guild_name: str = "Unknown",
) -> VerificationAPIResult:
    """Call the verification API with the images.

    Args:
        url (str): Verification endpoint URL.
        api_key (str | None): API key (optional).
        image1_url (str): URL of the first image (Discord CDN).
        image2_url (str): URL of the second image (Discord CDN).
        timeout_seconds (int): Timeout in seconds.
        guild_name (str): Guild name for logs.

    Returns:
        VerificationAPIResult: API call result with success status and response data.
    """
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key

    try:
        async with _API_SEMAPHORE:
            client = _get_client()

            # Download images from Discord CDN in parallel, stopping each
            # download at the size limit instead of buffering it whole
            t0 = time.perf_counter()
            # A failing download cancels its sibling; the group's errors are
            # unwrapped below so the caller sees the first real cause
            try:
                async with asyncio.TaskGroup() as downloads:
                    task1 = downloads.create_task(
                        _download_screenshot(
                            client=client,
                            url=image1_url,
                            label="image 1",
                            timeout_seconds=timeout_seconds,
                        )
                    )
                    task2 = downloads.create_task(
                        _download_screenshot(
                            client=client,
                            url=image2_url,
                            label="image 2",
                            timeout_seconds=timeout_seconds,
                        )
                    )
            except* Exception as group:
                raise group.exceptions[0] from None
            t1 = time.perf_counter()
            logger.debug(f"[{guild_name}] Images downloaded in {t1 - t0:.2f}s")

            download1 = task1.result()
            download2 = task2.result()
            if isinstance(download1, VerificationAPIResult):
                return download1
            if isinstance(download2, VerificationAPIResult):
                return download2
            image1_data = download1
            image2_data = download2

            logger.debug(
                f"[{guild_name}] Image sizes: "
                f"{len(image1_data) / 1024:.1f}KB, {len(image2_data) / 1024:.1f}KB"
            )

            # Create multipart form data
            files = {
                "image1": ("screenshot1.png", image1_data, "image/png"),
                "image2": ("screenshot2.png", image2_data, "image/png"),
            }

            # POST to verification API
            t2 = time.perf_counter()
            response = await client.post(
                url,
                files=files,
                headers=headers,
                timeout=timeout_seconds,
            )
            t3 = time.perf_counter()
            logger.debug(f"[{guild_name}] OCR API call took {t3 - t2:.2f}s")

            status_code = response.status_code

            if status_code == 200:
                data = response.json()
                return VerificationAPIResult(
                    success=True,
                    status_code=status_code,
                    response=VerificationAPIResponse.model_validate(data),
                )
            else:
                error_text = response.text
                return VerificationAPIResult(
                    success=False,
                    status_code=status_code,
                    error_message=error_text[:500],
                )

    except httpx.HTTPError as e:
        logger.error(f"[{guild_name}] Error calling verification API: {e}")
        return VerificationAPIResult(
            success=False,
            status_code=0,
            error_message=str(e),
        )
    except Exception as e:
        logger.exception(f"[{guild_name}] Unexpected error calling verification API: {e}")
        return VerificationAPIResult(
            success=False,
            status_code=0,
            error_message=str(e),
        )


def _parse_sync_response(response: httpx.Response) -> WarSyncResult:
    """Turn the HTTP answer of the sync endpoint into a result.

    Args:
        response (httpx.Response): Answer of the sync endpoint.

    Returns:
        WarSyncResult: Parsed outcome; a non-200 status or a malformed body fails it.
    """
    status_code = response.status_code
    if status_code != 200:
        return WarSyncResult(
            success=False,
            status_code=status_code,
            error_message=response.text[:500],
        )
    try:
        data = response.json()
        return WarSyncResult(
            success=bool(data.get("success", False)),
            status_code=status_code,
            war_number=data.get("war_number"),
            war_day=data.get("war_day"),
            error_message=None if data.get("success") else "API reported sync failure",
        )
    except (ValueError, AttributeError) as e:
        return WarSyncResult(
            success=False,
            status_code=status_code,
            error_message=f"Invalid sync response: {e}",
        )


async def sync_war(
    url: str,
    api_key: str,
    timeout_seconds: int = 30,
    label: str = "war sync",
) -> WarSyncResult:
    """Ask the verification API to refresh its war state from the game servers.

    Args:
        url (str): Sync endpoint URL (``POST``).
        api_key (str): API key sent as ``X-API-Key``; empty sends no header.
        timeout_seconds (int): Request timeout in seconds. Defaults to 30.
        label (str): Context prefix for log lines. Defaults to "war sync".

    Returns:
        WarSyncResult: Outcome of the call, never raises on HTTP errors.
    """
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key

    try:
        t0 = time.perf_counter()
        response = await _get_client().post(url, headers=headers, timeout=timeout_seconds)
        logger.debug(f"[{label}] Sync API call took {time.perf_counter() - t0:.2f}s")
        return _parse_sync_response(response)
    except httpx.HTTPError as e:
        logger.error(f"[{label}] Error calling war sync API: {e}")
        return WarSyncResult(success=False, status_code=0, error_message=str(e))
