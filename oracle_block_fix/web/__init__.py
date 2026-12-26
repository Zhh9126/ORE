"""web package: HTTP server, JSON API shell and embedded UI."""
from __future__ import annotations

from web.server import WebServer
from web.api import ApiHandler

__all__ = ["WebServer", "ApiHandler"]
