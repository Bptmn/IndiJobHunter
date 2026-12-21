"""The link from an offer to its runs in LangSmith.

LangSmith's project page takes its view from the URL, as LangSmith's own links do. The link opens
the trace of the run that analysed the offer (`peek`, `peeked_trace`: a run's trace has the run's
id; `start_time`: the run's, which is its trace's) with its tree filtered on the offer's id
(`run_detail_filter`): its line, which holds its whole way, its relevance and qualification,
their LLM steps and calls, its detail page (docs/models-and-costs.md). Without the run's start,
the link lists the project's runs filtered on the offer's `offer_id` metadata (`runview`,
`searchModel`, `timeModel`).
"""

import json
import re
from datetime import UTC, datetime
from urllib.parse import urlencode

# LangSmith keeps base traces 14 days: the list looks that far back, older runs are gone.
TRACES_KEPT = "14d"
_PROJECT_ID = re.compile(r"/projects/p/([0-9a-f-]{36})")


def _compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def offer_trace_url(
    project_url: str, offer_id: str, run_id: str, run_started_at: datetime | None
) -> str:
    """The runs of `offer_id` in the LangSmith project at `project_url`: in the trace of run
    `run_id`, which started at `run_started_at`, or listed across the project without it."""
    base = project_url.split("?")[0].rstrip("/")
    if run_started_at is None:
        offer_filter = (
            f'and(eq(metadata_key, "offer_id"), eq(metadata_value, {json.dumps(offer_id)}))'
        )
        params = {
            "runview": "runs",
            "timeModel": _compact({"duration": TRACES_KEPT}),
            "searchModel": _compact({"filter": offer_filter}),
        }
        return f"{base}?{urlencode(params)}"
    params = {
        "peek": run_id,
        "peeked_trace": run_id,
        "start_time": run_started_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "run_detail_filter": json.dumps(offer_id),
    }
    if project := _PROJECT_ID.search(base):
        params["peek_project"] = project.group(1)
    return f"{base}?{urlencode(params)}"
