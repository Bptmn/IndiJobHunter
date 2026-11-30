"""The migrations' names, checked without a database: each starts with the next number, so two
branches that each add the same number fail here instead of both applying, and the only gaps are
the migrations removed before the repository was published (docs/database.md)."""

import re

from indijobhunter.database import REMOVED_MIGRATIONS, migrations


def test_the_migrations_are_numbered_one_after_the_other() -> None:
    names = [path.name for path in migrations()]
    assert all(re.fullmatch(r"\d{4}_[a-z0-9_]+\.sql", name) for name in names), names
    numbers = [int(name[:4]) for name in names]
    expected = [n for n in range(1, max(numbers) + 1) if n not in REMOVED_MIGRATIONS]
    assert numbers == expected, names
