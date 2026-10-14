"""Conversion of submitted dashboard form values into typed config values."""

import json
import logging
from typing import Any

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption

logger = logging.getLogger(__name__)

# Bound the JSON payloads of table/embed options to prevent DoS
MAX_JSON_SIZE = 100_000  # 100KB
# Table column types whose cells hold Discord IDs (submitted as strings)
ID_COLUMN_TYPES = frozenset({"role", "channel", "voice_channel", "voice_channel_or_category"})

# Option types whose empty string is a valid value (clears or selects the empty option)
_PRESERVE_EMPTY_TYPES = frozenset(
    {ConfigOptionType.STRING, ConfigOptionType.TEXTAREA, ConfigOptionType.TEXT_CHOICE}
)

_EMBED_KEYS = frozenset(
    {
        "title",
        "description",
        "color",
        "thumbnail_url",
        "image_url",
        "footer_text",
        "footer_icon_url",
        "sections",
    }
)
_EMBED_URL_KEYS = ("thumbnail_url", "image_url", "footer_icon_url")


def parse_int(value: str) -> int:
    """Parse a whole number from form input.

    Args:
        value (str): Value as string

    Returns:
        int: Parsed number

    Raises:
        ValueError: If the value is not a whole number.
    """
    try:
        return int(value.strip())
    except ValueError:
        raise ValueError(f"'{value.strip()}' is not a valid number") from None


def convert_form_value(
    value: str,
    option_type: ConfigOptionType,
    option: ConfigOption | None = None,
) -> Any:
    """Convert a form value to the correct type.

    Args:
        value (str): Value as string
        option_type (ConfigOptionType): Option type
        option (ConfigOption | None): Complete option (for TABLE with columns)

    Returns:
        Any: Converted value

    Raises:
        ValueError: If the value is not a string, is not a valid number for
            numeric option types, or is malformed/oversized JSON for
            TABLE/EMBED/EMBED_SECTIONS. A malformed submission must surface an
            error rather than convert to None, which would silently overwrite
            the stored configuration.
    """
    if not isinstance(value, str):
        raise ValueError("value must be a string")

    if option_type in _PRESERVE_EMPTY_TYPES:
        return value

    if not value:
        return None

    match option_type:
        case ConfigOptionType.INTEGER | ConfigOptionType.CHANNEL | ConfigOptionType.ROLE:
            return parse_int(value)
        case ConfigOptionType.BOOLEAN:
            return value.lower() in ("true", "1", "on", "yes")
        case ConfigOptionType.CHANNEL_LIST | ConfigOptionType.ROLE_LIST:
            return [parse_int(v) for v in value.split(",") if v.strip()]
        case ConfigOptionType.TABLE:
            return _convert_table(value=value, option=option)
        case ConfigOptionType.EMBED:
            return _convert_embed(value)
        case ConfigOptionType.EMBED_SECTIONS:
            return _convert_embed_sections(value)
        case _:
            return value


def _load_json(*, value: str, label: str) -> Any:
    """Decode a bounded JSON payload submitted by the form.

    Args:
        value (str): Raw JSON text
        label (str): Payload name used in error messages ("table", "embed", ...)

    Returns:
        Any: Decoded JSON value

    Raises:
        ValueError: If the payload is oversized or not valid JSON.
    """
    if len(value) > MAX_JSON_SIZE:
        raise ValueError(f"{label} data is too large ({len(value)} bytes)")
    try:
        return json.loads(value)
    except json.JSONDecodeError as e:
        raise ValueError(f"{label} data is not valid JSON: {e}") from None


def _convert_table(*, value: str, option: ConfigOption | None) -> list[Any]:
    """Convert a TABLE payload, keeping only the declared columns.

    Args:
        value (str): Raw JSON text
        option (ConfigOption | None): Option declaring the table columns

    Returns:
        list[Any]: Table rows (cleaned when the option declares columns)

    Raises:
        ValueError: If the payload is oversized, invalid JSON or not a list.
    """
    data = _load_json(value=value, label="table")
    if not isinstance(data, list):
        raise ValueError("table data must be a list")
    if not option or not option.columns:
        return data

    valid_keys = {col["key"] for col in option.columns}
    int_columns = {col["key"] for col in option.columns if col.get("type") in ID_COLUMN_TYPES}
    return [
        _clean_table_row(row=row, valid_keys=valid_keys, int_columns=int_columns)
        for row in data
        if isinstance(row, dict)
    ]


def _clean_table_row(
    *, row: dict[str, Any], valid_keys: set[str], int_columns: set[str]
) -> dict[str, Any]:
    """Keep the declared keys of a table row and coerce role/channel IDs to int.

    Args:
        row (dict[str, Any]): Submitted row
        valid_keys (set[str]): Declared column keys
        int_columns (set[str]): Columns holding role or channel IDs

    Returns:
        dict[str, Any]: Cleaned row; invalid ID values are dropped
    """
    cleaned: dict[str, Any] = {}
    for key, col_value in row.items():
        if key not in valid_keys:
            continue
        if key in int_columns and col_value:
            if isinstance(col_value, int):
                cleaned[key] = col_value
            elif isinstance(col_value, str) and col_value.isdigit():
                cleaned[key] = int(col_value)
            # Anything else is an invalid ID: drop the key
            continue
        cleaned[key] = col_value
    return cleaned


def _convert_embed(value: str) -> dict[str, Any]:
    """Convert an EMBED payload, keeping the known keys and valid URLs.

    Args:
        value (str): Raw JSON text

    Returns:
        dict[str, Any]: Embed data

    Raises:
        ValueError: If the payload is oversized, invalid JSON or not an object.
    """
    data = _load_json(value=value, label="embed")
    if not isinstance(data, dict):
        raise ValueError("embed data must be an object")

    embed_data: dict[str, Any] = {k: v for k, v in data.items() if k in _EMBED_KEYS}

    # URLs must be a placeholder {xxx} or an http(s) URL
    for url_key in _EMBED_URL_KEYS:
        url_value = embed_data.get(url_key)
        if not isinstance(url_value, str) or not url_value.strip():
            continue
        if not _is_valid_embed_url(url_value.strip()):
            embed_data.pop(url_key, None)
            logger.warning(f"Invalid URL in {url_key}: must be placeholder or http URL")

    if "sections" in embed_data and not isinstance(embed_data["sections"], list):
        embed_data["sections"] = []
    return embed_data


def _is_valid_embed_url(url: str) -> bool:
    """Check whether an embed URL is a placeholder or an http(s) URL.

    Args:
        url (str): Stripped URL value

    Returns:
        bool: True if the URL is acceptable
    """
    is_placeholder = url.startswith("{") and url.endswith("}")
    return is_placeholder or url.startswith(("http://", "https://"))


def _convert_embed_sections(value: str) -> list[Any]:
    """Convert an EMBED_SECTIONS payload (a list, or an object with ``sections``).

    Args:
        value (str): Raw JSON text

    Returns:
        list[Any]: Section list

    Raises:
        ValueError: If the payload is oversized, invalid JSON or not a list.
    """
    data = _load_json(value=value, label="sections")
    if isinstance(data, dict) and "sections" in data:
        data = data["sections"]
    if not isinstance(data, list):
        raise ValueError("sections data must be a list")
    return data
