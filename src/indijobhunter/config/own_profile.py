"""What the onboarding starts from: a profile of one's own, on the defaults.

It takes the identity, the countries and the country one lives in, on the default contract type,
with what the user looks for and avoids (which the LinkedIn import may have guessed for them to
rewrite); they set the rest on the Search criteria page. Every profile is scored on the same
criteria (`analysis/criteria.py`).
"""

from pathlib import Path

from indijobhunter.config.loader import validate_config_data
from indijobhunter.config.profile import CvDetails, Identity, Profile
from indijobhunter.domain.items import ContractType

# The contract types a new profile accepts: freelance, the product's positioning.
DEFAULT_CONTRACT_TYPES = [ContractType.FREELANCE]


def own_profile(
    identity: Identity,
    countries: list[str],
    residence_country: str,
    looking_for: str,
    avoid: str,
    cv: CvDetails | None = None,
) -> Profile:
    """A profile of one's own: the user's identity, the countries where the offers are searched,
    the country they live in, and what they look for and avoid (the LinkedIn import's guess, or
    empty), on the defaults (freelance, full remote, no title word, no minimum rate or
    budget), with what a CV shows beyond the identity (the LinkedIn import's education and
    certifications), checked whole. The Search criteria page shows it next, for the user to
    correct."""
    data = {
        "identity": identity.model_dump(),
        "looking_for": looking_for,
        "avoid": avoid,
        "cv": (cv or CvDetails()).model_dump(),
        "contract_types": DEFAULT_CONTRACT_TYPES,
        "work_mode": {
            # Full remote alone: hybrid would need the home city before the profile is usable,
            # which the Search criteria page asks for only once the user ticks it.
            "accepted": ["full_remote"],
            "countries": countries,
            "residence_country": residence_country,
        },
    }
    return validate_config_data(Path("profile"), Profile, data)
