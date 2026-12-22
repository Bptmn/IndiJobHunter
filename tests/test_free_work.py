import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fakes import keyword_hits

from indijobhunter.domain.items import ContractType, MissionDuration, RemotePolicy
from indijobhunter.domain.output import SourceErrorKind
from indijobhunter.sources.base import SearchRequest, SearchScope, SourceError
from indijobhunter.sources.free_work import FreeWorkOptions, FreeWorkSource

PAGE = json.loads(Path(__file__).parent.joinpath("fixtures/free_work_page.json").read_text())
EARLY = datetime(2000, 1, 1, tzinfo=UTC)


def make_source(handler, *, sleeps=None, clock=None, **options):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    sleeps = [] if sleeps is None else sleeps
    extra = {} if clock is None else {"clock": clock}
    return FreeWorkSource(FreeWorkOptions(**options), client=client, sleep=sleeps.append, **extra)


def fetch(source, *, since=EARLY, keywords=(), scope=None):
    """The full feed by default; one query per keyword when given, as the graph asks."""
    request = SearchRequest(since=since, keywords=tuple(keywords), scope=scope or SearchScope())
    return source.fetch_offers(request)


def numbered(page: int, answer: dict = PAGE) -> dict:
    """The fixture page with ids of its own, as each page of the site lists other offers (the
    source keeps an offer listed twice once)."""
    members = [{**member, "id": f"{member['id']}{page}"} for member in answer["hydra:member"]]
    return {**answer, "hydra:member": members}


def json_handler(requests):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=PAGE)

    return handler


def test_the_feed_is_read_down_to_the_cursor():
    requests: list[httpx.Request] = []
    since = datetime(2026, 10, 20, 0, 0, tzinfo=UTC)  # between offers 3 and 4
    result = fetch(make_source(json_handler(requests)), since=since)
    assert [i.native_id for i in result.items] == ["900001", "900002", "900003"]
    assert result.new_cursor == datetime.fromisoformat("2026-10-20T16:50:40+02:00")
    assert len(requests) == 1


def test_nothing_new_gives_no_cursor():
    result = fetch(make_source(json_handler([])), since=datetime(2030, 1, 1, tzinfo=UTC))
    assert result.items == []
    assert result.new_cursor is None


def test_the_feed_asks_for_contractor_postings_a_hundred_per_page():
    requests: list[httpx.Request] = []
    fetch(make_source(json_handler(requests)))
    request = requests[0]
    assert request.url.path == "/api/job_postings"
    assert request.url.params["contracts"] == "contractor"
    assert request.url.params["itemsPerPage"] == "100"
    assert request.url.params["page"] == "1"
    assert request.headers["User-Agent"] == (
        "IndiJobHunter/0.1 (+https://github.com/Bptmn/IndiJobHunter)"
    )


def test_pages_are_read_with_a_pause_until_the_last_one():
    last_page = {**PAGE, "hydra:view": {"@type": "hydra:PartialCollectionView"}}
    pages = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["page"])
        return httpx.Response(200, json=numbered(len(pages), PAGE if len(pages) < 3 else last_page))

    sleeps: list[float] = []
    result = fetch(make_source(handler, sleeps=sleeps))
    assert pages == ["1", "2", "3"]
    assert sleeps == [1.0, 1.0]
    assert len(result.items) == 12


def test_the_page_cap_stops_the_reading_and_marks_it_truncated(caplog):
    pages = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["page"])
        return httpx.Response(200, json=numbered(len(pages)))

    with caplog.at_level("WARNING", logger="indijobhunter.sources.free_work"):
        result = fetch(make_source(handler, max_pages=2))
    assert pages == ["1", "2"]
    assert result.truncated is True
    assert result.new_cursor == datetime.fromisoformat("2026-10-20T16:50:40+02:00")
    assert len(result.items) == 8
    assert "max_pages=2" in caplog.text
    assert "8 items" in caplog.text


def test_reaching_the_cursor_within_the_cap_is_no_truncation(caplog):
    since = datetime(2026, 10, 20, 0, 0, tzinfo=UTC)
    with caplog.at_level("WARNING"):
        result = fetch(make_source(json_handler([]), max_pages=1), since=since)
    assert result.truncated is False
    assert caplog.text == ""


def test_a_last_page_at_the_cap_is_no_truncation():
    last_page = {**PAGE, "hydra:view": {"@type": "hydra:PartialCollectionView"}}
    result = fetch(make_source(lambda request: httpx.Response(200, json=last_page), max_pages=1))
    assert result.truncated is False


def test_a_full_posting_maps_to_the_common_format():
    item = fetch(make_source(json_handler([]))).items[0]
    assert item.source == "free_work"
    assert item.title == "Senior Python AI Engineer"
    assert item.url == (
        "https://www.free-work.com/fr/tech-it/job-mission/developpeur-python/"
        "senior-python-ai-engineer"
    )
    assert item.facts.remote_policy == RemotePolicy.FULL_REMOTE
    assert item.facts.daily_rate_min == 600
    assert item.facts.daily_rate_max == 700
    assert item.facts.skills == ["Python", "LangGraph"]
    assert item.facts.company == "ACME Conseil"
    assert item.facts.extra["duration_value"] == 6
    assert item.facts.duration is MissionDuration.LONG  # 6 months
    assert item.facts.extra["starts_at"] == "2026-11-02T00:00:00+01:00"
    assert item.text.startswith(
        "Build LLM pipelines for ACME Conseil.\n\nStack : Python & LangGraph.\n\n- Design agents"
    )
    assert "## Profile\n\n8 years of Python." in item.text
    assert "## Company\n\nACME Conseil is a fictional consultancy." in item.text


def test_a_posting_applied_to_on_the_site_states_its_form_questions_in_order():
    facts = fetch(make_source(json_handler([]))).items[0].facts
    assert facts.apply_url is None  # applied to on Free-Work itself
    assert [(q.text, q.choices) for q in facts.application_questions] == [
        ("Are you available to start within a month?", ["OUI", "NON"]),
        ("Describe an agent you shipped to production.", []),
    ]  # the blank one left out


def test_a_multiple_choice_question_is_answered_in_words():
    member = {**PAGE["hydra:member"][0]}
    form = member["applicationForm"]
    multiple = {**form["questions"][1], "type": "multiple_choice"}
    member["applicationForm"] = {**form, "questions": [multiple]}
    answer = {**PAGE, "hydra:member": [member]}
    source = make_source(lambda request: httpx.Response(200, json=answer))
    [question] = fetch(source).items[0].facts.application_questions
    assert question.choices == []


def test_a_posting_applied_to_elsewhere_states_the_address():
    facts = fetch(make_source(json_handler([]))).items[1].facts
    assert facts.apply_url == "https://careers.example.com/jobs/data-engineer"
    assert facts.application_questions == []


def test_an_application_address_that_is_no_web_address_is_left_out():
    for address in ("javascript:alert(1)", "http://careers.example.com/jobs/1"):
        member = {**PAGE["hydra:member"][1], "applicationUrl": address}
        answer = {**PAGE, "hydra:member": [member]}
        source = make_source(lambda request, answer=answer: httpx.Response(200, json=answer))
        assert fetch(source).items[0].facts.apply_url is None


def test_a_partly_remote_posting_is_hybrid_and_states_its_city():
    item = fetch(make_source(json_handler([]))).items[1]
    assert item.facts.remote_policy == RemotePolicy.HYBRID
    assert item.facts.locality == "Lyon"
    assert "## Profile" not in item.text


def test_a_sparse_posting_states_none_of_what_it_lacks():
    item = fetch(make_source(json_handler([]))).items[2]
    assert item.text == ""
    assert item.url == "https://www.free-work.com/fr/tech-it/job-mission/mission-sans-description"
    assert item.facts.remote_policy is None
    assert item.facts.skills == []
    assert item.facts.company is None
    assert item.facts.locality is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={}),
        httpx.Response(200, json=[1]),
        httpx.Response(200, text="<html>nope</html>"),
        httpx.Response(200, json={"hydra:member": [{"id": 1}]}),
        httpx.Response(404),
    ],
)
def test_an_answer_in_another_shape_is_a_source_error(response):
    with pytest.raises(SourceError) as exc_info:
        fetch(make_source(lambda request: response))
    assert exc_info.value.kind == SourceErrorKind.UNEXPECTED_FORMAT


# --- keywords mode -----------------------------------------------------------------------------


def _member(native_id: int, published_at: str) -> dict:
    return {**PAGE["hydra:member"][0], "id": native_id, "publishedAt": published_at}


def _page(*members: dict, has_next: bool = False) -> dict:
    view = {"@type": "hydra:PartialCollectionView"}
    if has_next:
        view["hydra:next"] = "/job_postings?page=next"
    return {"hydra:member": list(members), "hydra:view": view}


def single_page_handler(requests):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={**PAGE, "hydra:view": {}})

    return handler


def keyword_handler(requests, answers):
    """Answer by (searchKeywords, page): `answers` maps (keyword, page) to a payload."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        key = (request.url.params["searchKeywords"], int(request.url.params["page"]))
        return httpx.Response(200, json=answers[key])

    return handler


def test_searches_by_keyword_with_a_page_cap_per_query():
    assert FreeWorkOptions().max_pages == 30
    assert make_source(json_handler([])).supports_keywords is True


def test_keywords_mode_runs_one_dated_query_per_keyword():
    requests: list[httpx.Request] = []
    answers = {
        ("LLM", 1): _page(_member(1, "2026-10-20T10:00:00+00:00")),
        ("agents IA", 1): _page(_member(2, "2026-10-20T11:00:00+00:00")),
    }
    source = make_source(keyword_handler(requests, answers))
    fetch(source, keywords=["LLM", "agents IA"])
    assert [r.url.params["searchKeywords"] for r in requests] == ["LLM", "agents IA"]
    for request in requests:
        assert request.url.params["order"] == "date"
        assert request.url.params["contracts"] == "contractor"
        assert request.url.params["itemsPerPage"] == "100"
        assert request.url.params["page"] == "1"


def test_keywords_mode_unions_by_id_and_counts_hits_per_keyword():
    answers = {
        ("LLM", 1): _page(
            _member(1, "2026-10-20T12:00:00+00:00"), _member(2, "2026-10-20T10:00:00+00:00")
        ),
        ("RAG", 1): _page(
            _member(3, "2026-10-20T13:00:00+00:00"), _member(2, "2026-10-20T10:00:00+00:00")
        ),
        ("MCP", 1): _page(),
    }
    result = fetch(make_source(keyword_handler([], answers)), keywords=["LLM", "RAG", "MCP"])
    assert [i.native_id for i in result.items] == ["1", "2", "3"]
    assert keyword_hits(result) == {"LLM": 2, "RAG": 2}
    assert result.new_cursor == datetime(2026, 10, 20, 13, 0, tzinfo=UTC)
    assert result.truncated is False


def test_keywords_mode_cursor_never_passes_the_fetch_start():
    """Queries run one after another: an offer published meanwhile for an earlier keyword would
    be lost if the cursor jumped to the newest item of a later query."""
    started = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    answers = {
        ("LLM", 1): _page(_member(1, "2026-10-20T11:00:00+00:00")),
        ("RAG", 1): _page(_member(2, "2026-10-20T12:00:20+00:00")),  # published during the fetch
    }
    result = fetch(
        make_source(keyword_handler([], answers), clock=lambda: started), keywords=["LLM", "RAG"]
    )
    assert [i.native_id for i in result.items] == ["1", "2"]
    assert result.new_cursor == started


def test_keywords_mode_cursor_is_the_newest_item_when_older_than_fetch_start():
    started = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    answers = {("LLM", 1): _page(_member(1, "2026-10-20T11:00:00+00:00"))}
    result = fetch(
        make_source(keyword_handler([], answers), clock=lambda: started), keywords=["LLM"]
    )
    assert result.new_cursor == datetime(2026, 10, 20, 11, 0, tzinfo=UTC)


def test_keywords_mode_without_items_gives_no_cursor():
    answers = {("LLM", 1): _page()}
    result = fetch(make_source(keyword_handler([], answers)), keywords=["LLM"])
    assert result.new_cursor is None


def test_full_feed_cursor_never_passes_the_fetch_start():
    # As with keywords, and as every source: a date ahead of the fetch start never moves the
    # cursor past it.
    started = datetime(2000, 6, 1, tzinfo=UTC)
    result = fetch(make_source(json_handler([]), clock=lambda: started, max_pages=1))
    assert result.new_cursor == started
    result = fetch(make_source(json_handler([]), max_pages=1))
    assert result.new_cursor == datetime.fromisoformat("2026-10-20T16:50:40+02:00")


def test_keywords_mode_stops_at_cursor_for_each_query():
    since = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
    requests: list[httpx.Request] = []
    answers = {
        ("LLM", 1): _page(
            _member(1, "2026-10-20T12:00:00+00:00"),
            _member(2, "2026-10-19T12:00:00+00:00"),  # older than the cursor
            has_next=True,
        ),
        ("RAG", 1): _page(_member(3, "2026-10-20T10:00:00+00:00"), has_next=True),
        ("RAG", 2): _page(_member(4, "2026-10-18T12:00:00+00:00")),
    }
    result = fetch(
        make_source(keyword_handler(requests, answers)), since=since, keywords=["LLM", "RAG"]
    )
    assert [(r.url.params["searchKeywords"], r.url.params["page"]) for r in requests] == [
        ("LLM", "1"),
        ("RAG", "1"),
        ("RAG", "2"),
    ]
    assert [i.native_id for i in result.items] == ["1", "3"]
    assert keyword_hits(result) == {"LLM": 1, "RAG": 1}


def test_keywords_mode_delay_applies_between_all_requests():
    answers = {
        ("LLM", 1): _page(_member(1, "2026-10-20T12:00:00+00:00"), has_next=True),
        ("LLM", 2): _page(_member(2, "2026-10-20T11:00:00+00:00")),
        ("RAG", 1): _page(_member(3, "2026-10-20T10:00:00+00:00")),
        ("MCP", 1): _page(),
    }
    sleeps: list[float] = []
    requests: list[httpx.Request] = []
    fetch(
        make_source(keyword_handler(requests, answers), sleeps=sleeps),
        keywords=["LLM", "RAG", "MCP"],
    )
    assert len(requests) == 4
    assert sleeps == [1.0, 1.0, 1.0]


def test_keywords_mode_truncation_names_the_keyword(caplog):
    answers = {
        ("LLM", 1): _page(_member(1, "2026-10-20T12:00:00+00:00"), has_next=True),
        ("RAG", 1): _page(_member(2, "2026-10-20T11:00:00+00:00")),
    }
    with caplog.at_level("WARNING", logger="indijobhunter.sources.free_work"):
        result = fetch(
            make_source(keyword_handler([], answers), max_pages=1), keywords=["LLM", "RAG"]
        )
    assert result.truncated is True
    assert [i.native_id for i in result.items] == ["1", "2"]  # RAG is still read
    assert "'LLM'" in caplog.text
    assert "max_pages=1" in caplog.text
    assert "'RAG'" not in caplog.text


@pytest.mark.parametrize("refusal", [403, 429, 503])
def test_a_refusal_after_a_page_keeps_what_was_read_and_holds_the_cursor(refusal, caplog):
    answers = {
        ("LLM", 1): _page(_member(1, "2026-10-20T12:00:00+00:00")),
        ("RAG", 1): _page(_member(2, "2026-10-20T11:00:00+00:00"), has_next=True),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.url.params["searchKeywords"], int(request.url.params["page"]))
        if key in answers:
            return httpx.Response(200, json=answers[key])
        return httpx.Response(refusal)  # RAG's second page, then MCP

    with caplog.at_level("WARNING", logger="indijobhunter.sources.free_work"):
        result = fetch(make_source(handler), keywords=["LLM", "RAG", "MCP"])
    assert [i.native_id for i in result.items] == ["1", "2"]
    assert result.new_cursor is None  # the next run reads the window again
    assert result.truncated is True
    assert "search stopped" in caplog.text and "2 pages read, 2 offers kept" in caplog.text


def test_a_refusal_before_any_page_fails_the_source():
    with pytest.raises(SourceError):
        fetch(make_source(lambda request: httpx.Response(403)), keywords=["LLM"])


def test_a_changed_answer_after_a_page_still_fails_the_source():
    answers = {("LLM", 1): _page(_member(1, "2026-10-20T12:00:00+00:00"))}

    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.url.params["searchKeywords"], int(request.url.params["page"]))
        return httpx.Response(200, json=answers.get(key, {"unexpected": True}))

    with pytest.raises(SourceError) as error:
        fetch(make_source(handler), keywords=["LLM", "RAG"])
    assert error.value.kind is SourceErrorKind.UNEXPECTED_FORMAT


def test_keywords_mode_skips_blank_keywords():
    requests: list[httpx.Request] = []
    answers = {("LLM", 1): _page(_member(1, "2026-10-20T12:00:00+00:00"))}
    result = fetch(make_source(keyword_handler(requests, answers)), keywords=["  ", "LLM", ""])
    assert len(requests) == 1
    assert keyword_hits(result) == {"LLM": 1}


@pytest.mark.parametrize("keywords", [(), ("", "  ")])
def test_keywords_mode_without_keywords_behaves_like_full_feed(keywords, caplog):
    requests: list[httpx.Request] = []
    with caplog.at_level("INFO", logger="indijobhunter.sources.free_work"):
        result = fetch(make_source(single_page_handler(requests)), keywords=keywords)
    assert "searchKeywords" not in requests[0].url.params
    assert "order" not in requests[0].url.params
    assert len(result.items) == 4
    assert keyword_hits(result) == {}
    assert "full feed" in caplog.text


def test_maps_the_contract_types_into_our_vocabulary():
    items = fetch(make_source(json_handler([]))).items
    # "volunteer" is not a contract type we know: dropped.
    assert items[0].facts.contract_types == [ContractType.FREELANCE, ContractType.PERMANENT]
    assert items[1].facts.contract_types == []


def test_the_profile_contract_types_become_the_contracts_filter():
    requests: list[httpx.Request] = []
    scope = SearchScope(contract_types=(ContractType.PERMANENT, ContractType.FIXED_TERM))
    fetch(make_source(json_handler(requests)), scope=scope)
    assert requests[0].url.params.get_list("contracts") == ["permanent", "fixed-term"]


@pytest.mark.parametrize(
    ("value", "period", "bucket"),
    [
        (6, "month", MissionDuration.LONG),
        (1, "year", MissionDuration.LONG),
        (20, "day", MissionDuration.SHORT),
        (3, "month", MissionDuration.INTERMEDIATE),
        (None, "month", None),
        (6, None, None),
        (6, "fortnight", None),  # a unit never seen
        (0, "month", None),
    ],
)
def test_the_duration_is_read_in_its_unit(value, period, bucket):
    posting = _member(1, "2026-10-20T12:00:00+00:00") | {
        "durationValue": value,
        "durationPeriod": period,
    }
    page = _page(posting)
    item = fetch(make_source(lambda request: httpx.Response(200, json=page))).items[0]
    assert item.facts.duration is bucket
