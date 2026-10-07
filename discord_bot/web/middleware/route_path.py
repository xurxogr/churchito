"""Route path resolution for middlewares that match on paths."""

from starlette.types import Scope


def get_route_path(scope: Scope) -> str:
    """Return the path the router sees, i.e. without the mounted ``root_path``.

    Behind a proxy (``root_path="/bot"``) ``request.url.path`` is the full
    ``/bot/auth/login`` while routes and path-based rules are written as
    ``/auth/login``. Same semantics as Starlette's private helper: the prefix is
    only stripped when it is followed by ``/`` or ends the path.

    Args:
        scope (Scope): ASGI scope of the request.

    Returns:
        str: Path relative to the application root.
    """
    path: str = scope["path"]
    root_path: str = scope.get("root_path", "")
    if not root_path or not path.startswith(root_path):
        return path
    if path == root_path:
        return ""
    if path[len(root_path)] == "/":
        return path[len(root_path) :]
    return path
