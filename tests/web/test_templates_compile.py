"""Every Jinja template must at least compile.

Router tests mock the template engine, so a stray tag only shows up when a
real page is rendered in production. Compiling each file here catches that
before deploy.
"""

import re

import pytest
from jinja2 import Environment, FileSystemLoader

from discord_bot.web.app import WEB_DIR

TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
TEMPLATE_NAMES = sorted(
    str(path.relative_to(TEMPLATES_DIR)) for path in TEMPLATES_DIR.rglob("*.html")
)


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_template_compiles(name: str) -> None:
    """Parsing the template raises on unbalanced or unknown tags.

    Args:
        name (str): Template path relative to the templates directory.
    """
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)

    env.get_template(name)


def test_all_templates_are_covered() -> None:
    """Guard against the glob silently finding nothing."""
    assert "partials/cog_settings.html" in TEMPLATE_NAMES


# `${role.name}` / `${emoji.url}` etc. inside a template literal that ends up in
# innerHTML. Discord-provided names must go through escapeHtml() first.
RAW_INTERPOLATION = re.compile(r"\$\{(?!escapeHtml\()[a-zA-Z_]+(?:\[\w+\])?\.(?:name|url|color)\}")


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_no_unescaped_discord_names_in_markup(name: str) -> None:
    """Role, channel and emoji names are attacker-controlled; never inline them raw.

    Args:
        name (str): Template path relative to the templates directory.
    """
    source = (TEMPLATES_DIR / name).read_text(encoding="utf-8")

    hits = [m.group(0) for m in RAW_INTERPOLATION.finditer(source)]

    assert hits == [], f"{name}: wrap with escapeHtml(): {hits}"


def test_escape_helper_is_shipped_and_loaded() -> None:
    """Every page relies on the shared escapeHtml(); it must exist and be loaded."""
    helper = STATIC_DIR / "js" / "escape.js"
    base = (TEMPLATES_DIR / "base.html").read_text(encoding="utf-8")

    assert helper.is_file()
    assert "window.escapeHtml = escapeHtml" in helper.read_text(encoding="utf-8")
    assert "/static/js/escape.js" in base


def test_htmx_is_vendored_not_loaded_from_a_cdn() -> None:
    """The CSP only trusts 'self', so htmx must ship with the app, never from a CDN."""
    htmx = STATIC_DIR / "js" / "htmx.min.js"
    base = (TEMPLATES_DIR / "base.html").read_text(encoding="utf-8")

    assert htmx.is_file()
    assert 'version:"1.9.10"' in htmx.read_text(encoding="utf-8")
    assert "/static/js/htmx.min.js" in base
    for template in TEMPLATES_DIR.rglob("*.html"):
        text = template.read_text(encoding="utf-8")
        assert "unpkg.com" not in text, template.name
        assert '<script src="http' not in text, template.name
