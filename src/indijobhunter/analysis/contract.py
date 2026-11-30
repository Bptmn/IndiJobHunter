"""Deterministic contract-type filter: on the contract types a source states (pre-filter), then
on those the extraction reads in the text, like the work-mode filter."""

from indijobhunter.domain.items import ContractType


def contract_accepted(offer: list[ContractType], accepted: list[ContractType]) -> bool | None:
    """Whether one of the offer's contract types is accepted; None when the offer states none.

    An offer can list several types (a mission open as freelance or permanent): one accepted type
    is enough. An unknown contract type never excludes an offer, as a false exclusion would hide
    an offer the user may want.
    """
    if not offer:
        return None
    return bool(set(offer) & set(accepted))
