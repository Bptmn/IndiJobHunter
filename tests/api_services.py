"""The API's services in tests: the app's password made for the tests, the parameters given, and
for what a test does not exercise, a results database with nothing stored and nothing to delete."""

from typing import Any

from sign_in import APP_PASSWORD

from indijobhunter.api import ApiServices
from indijobhunter.config.parameter_store import ParameterStore
from indijobhunter.reporting.inbox import PostgresInbox, StoredRun


class NothingStored(PostgresInbox):
    """The results of a test that reads none: no run stored yet. Any other read reaches no
    database and fails."""

    def __init__(self) -> None:
        super().__init__("postgresql://nothing-stored.invalid")

    def latest_run(self) -> StoredRun | None:
        return None


def _delete_nothing() -> None:
    """Starting again from zero, for a test that does not."""


def api_services(parameters: ParameterStore, **services: Any) -> ApiServices:
    """`ApiServices` of the tests' password over `parameters`, with the `services` the test names
    in place of the defaults."""
    defaults: dict[str, Any] = {"inbox": NothingStored(), "delete_all_data": _delete_nothing}
    return ApiServices(password=APP_PASSWORD, parameters=parameters, **(defaults | services))
