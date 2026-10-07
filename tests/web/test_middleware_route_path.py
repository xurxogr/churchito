"""Tests for the route path helper shared by path-matching middlewares."""

import pytest

from discord_bot.web.middleware.route_path import get_route_path


@pytest.mark.parametrize(
    ("path", "root_path", "expected"),
    [
        ("/auth/login", "", "/auth/login"),
        ("/bot/auth/login", "/bot", "/auth/login"),
        ("/bot", "/bot", ""),
        ("/botnet/auth/login", "/bot", "/botnet/auth/login"),
        ("/auth/login", "/bot", "/auth/login"),
    ],
)
def test_strips_only_a_mounted_prefix(path: str, root_path: str, expected: str) -> None:
    """The root_path is removed only when it is a real path segment prefix."""
    assert get_route_path({"path": path, "root_path": root_path}) == expected


def test_defaults_to_no_root_path() -> None:
    """A scope without root_path returns the path unchanged."""
    assert get_route_path({"path": "/x"}) == "/x"
