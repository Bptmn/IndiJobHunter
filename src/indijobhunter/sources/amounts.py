"""Amounts written by people ("1 200 €", "600€ HT"), shared by the sources that read them."""

import re

# A daily rate outside these bounds, in euros, is a misread or another unit.
PLAUSIBLE_DAILY_RATE = (100.0, 3000.0)


def euros(amount: str) -> float:
    """The number of an amount whose digits may be grouped by spaces or dots ("1 200", "1.200")."""
    return float(re.sub(r"\D", "", amount))
