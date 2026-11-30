"""HTTP API over the core, for the web interface: parameters, keywords, runs and results.

A thin layer: every route calls an existing function of the core, for the signed-in user. Start it
with `indijobhunter api`; `indijobhunter openapi` writes its OpenAPI schema.
"""

from indijobhunter.api.app import create_app
from indijobhunter.api.services import ApiServices

__all__ = ["ApiServices", "create_app"]
