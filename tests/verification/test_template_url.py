"""Tests for the welcome card template URL guard."""

import ipaddress

import pytest

from discord_bot.verification.config import VERIFICATION_CONFIG_SCHEMA
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.handlers import template_url
from discord_bot.verification.handlers.template_url import (
    resolve_public_url,
    validate_template_url,
)


class TestValidateTemplateUrl:
    """Syntactic checks applied when the option is saved."""

    @pytest.mark.parametrize("value", ["", "   ", "https://cdn.example.com/card.png"])
    def test_accepts_empty_and_public_https(self, value: str) -> None:
        """Empty disables the card; a public https URL is fine."""
        assert validate_template_url(value) is None

    @pytest.mark.parametrize(
        ("value", "fragment"),
        [
            (123, "https://"),
            ("not a url", "https://"),
            ("http://cdn.example.com/card.png", "https://"),
            ("ftp://cdn.example.com/card.png", "https://"),
            ("https:///card.png", "no host"),
            ("https://user:pw@cdn.example.com/card.png", "credentials"),
            ("https://cdn.example.com:8443/card.png", "standard https port"),
            ("https://cdn.example.com:abc/card.png", "Invalid URL"),
            ("https://127.0.0.1/card.png", "not an IP address"),
            ("https://[::1]/card.png", "not an IP address"),
            ("https://169.254.169.254/latest/meta-data", "not an IP address"),
            ("https://localhost/card.png", "public host"),
            ("https://db.internal/card.png", "public host"),
            ("https://printer.local/card.png", "public host"),
            ("https://intranet/card.png", "public host"),
        ],
    )
    def test_rejects_non_public_urls(self, value: object, fragment: str) -> None:
        """Anything that is not a public https hostname is refused with a hint."""
        error = validate_template_url(value)

        assert error is not None
        assert fragment in error

    def test_option_uses_the_validator(self) -> None:
        """The dashboard option rejects a private URL through its custom validator."""
        option = VERIFICATION_CONFIG_SCHEMA.get_option(ConfigKey.WELCOME_CARD_TEMPLATE_URL)
        assert option is not None

        valid, error = option.validate_value("https://localhost/card.png")

        assert valid is False
        assert error is not None
        assert "public host" in error


class TestResolvePublicUrl:
    """DNS check applied right before each request."""

    @pytest.fixture
    def resolver(self, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
        """Stub DNS with a host -> addresses table.

        Returns:
            dict[str, list[str]]: Table tests fill in.
        """
        table: dict[str, list[str]] = {}

        async def resolve(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
            return [ipaddress.ip_address(a) for a in table.get(host, [])]

        monkeypatch.setattr(template_url, "resolve_host_addresses", resolve)
        return table

    @pytest.mark.asyncio
    async def test_public_address_passes(self, resolver: dict[str, list[str]]) -> None:
        """A host resolving only to public addresses is allowed."""
        resolver["cdn.example.com"] = ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"]

        assert await resolve_public_url("https://cdn.example.com/card.png") is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "address",
        ["10.0.0.5", "172.16.3.4", "192.168.1.1", "127.0.0.1", "169.254.169.254", "::1", "fd00::1"],
    )
    async def test_private_address_is_refused(
        self, resolver: dict[str, list[str]], address: str
    ) -> None:
        """Private, loopback, link-local and ULA ranges are refused."""
        resolver["cdn.example.com"] = [address]

        error = await resolve_public_url("https://cdn.example.com/card.png")

        assert error is not None
        assert "non-public" in error

    @pytest.mark.asyncio
    async def test_mixed_answers_are_refused(self, resolver: dict[str, list[str]]) -> None:
        """One private address among public ones is enough to refuse (rebinding games)."""
        resolver["cdn.example.com"] = ["93.184.216.34", "10.0.0.5"]

        assert await resolve_public_url("https://cdn.example.com/card.png") is not None

    @pytest.mark.asyncio
    async def test_unresolvable_host_is_refused(self, resolver: dict[str, list[str]]) -> None:
        """A host with no answer cannot be fetched."""
        error = await resolve_public_url("https://nowhere.example.com/card.png")

        assert error is not None
        assert "could not be resolved" in error

    @pytest.mark.asyncio
    async def test_shape_problems_skip_dns(self, resolver: dict[str, list[str]]) -> None:
        """A malformed URL is refused without resolving anything."""
        error = await resolve_public_url("http://cdn.example.com/card.png")

        assert error is not None
        assert "https://" in error


class TestResolveHostAddresses:
    """The real resolver degrades to an empty list on failure."""

    @pytest.mark.asyncio
    async def test_unknown_host_returns_empty_list(self) -> None:
        """A name that cannot exist resolves to nothing instead of raising."""
        assert await template_url.resolve_host_addresses("nonexistent.invalid") == []

    @pytest.mark.asyncio
    async def test_resolves_loopback_name(self) -> None:
        """The loopback name resolves to loopback addresses only."""
        addresses = await template_url.resolve_host_addresses("localhost")

        assert addresses
        assert all(address.is_loopback for address in addresses)
