"""What the steps that read the sites tell while they go, beside the start and end of each branch
that LangGraph streams on its own.

`collect_offers` tells when each source starts reading and when it ends, with its offers or its
failure; `fetch_offer_details` tells, as each offer asks for its page and as each page is gone
through, how many pages the source's offers asked for so far and how many it went through:
opened, or passed without a request once its site refused or its page budget ran out (the offer
keeps its summary). A source's collection is one call and its pages a queue (one page at a time
per source, as the sites ask), so without them a step that reads LinkedIn for minutes shows
nothing until it ends. The nodes write these events to LangGraph's `custom` stream, which the
runner hands to its caller (`on_source_progress`); they hold counts and source names only, never
an offer's text.
"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel

# The steps that read the sites, and so report each source's share.
SourceStep = Literal["collect_offers", "fetch_offer_details"]


class SourceProgress(BaseModel):
    """A source's share of a step that reads its site, as it moves.

    For `collect_offers`: `started`, then `finished` with the offers it collected in `count`, or
    `failed`. For `fetch_offer_details`: `started` with the first page asked for, then `advanced`
    each time an offer asks for a page (`total`, the pages asked for so far) or a page is gone
    through (`count`); the step's end, once every offer's way ended, ends the source's share.
    """

    node: SourceStep
    source: str
    event: Literal["started", "advanced", "finished", "failed"]
    count: int = 0
    total: int | None = None
    at: AwareDatetime
