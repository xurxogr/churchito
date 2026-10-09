"""Parsing of the optional date argument of the war commands.

Slash commands have no date type, so the user types the date as text. Only
two unambiguous formats are accepted, both read as UTC.
"""

from datetime import UTC, datetime

WAR_DATE_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d")
WAR_DATE_FORMAT_HINT = "YYYY-MM-DD or YYYY-MM-DD HH:MM (UTC)"


def parse_war_date(text: str) -> datetime:
    """Parse a user-typed date into a UTC instant.

    Args:
        text (str): ``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM``; surrounding spaces are ignored.

    Returns:
        datetime: The instant, timezone-aware in UTC; a bare date means midnight.

    Raises:
        ValueError: If the text matches none of the accepted formats.
    """
    cleaned = text.strip()
    for fmt in WAR_DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"Invalid date {text!r}, expected {WAR_DATE_FORMAT_HINT}")
