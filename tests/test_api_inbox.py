"""The inbox routes: offers across runs with the user's tracking status, one offer in full, the
decision on an offer, the latest run and the history of the runs.

The tests run on the test database (docs/database.md; skipped without one): a real run (fake
source, scripted LLM) whose results the `postgres_results` output writes, then read them through
the API, signed in with the tests' password (sign_in.py).
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import pytest
from api_services import api_services
from fakes import FakeSource, ScriptedLLM, realistic_llm
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from pydantic import BaseModel
from sign_in import sign_in_headers

from indijobhunter.analysis.application_draft import MAX_DRAFT_CHARS, ApplicationDraftOutput
from indijobhunter.analysis.cv_tailoring import CvTailoringOutput, TailoredPosition
from indijobhunter.api import create_app
from indijobhunter.api.offer_retention import delete_old_offers
from indijobhunter.config.postgres_parameter_store import PostgresParameterStore
from indijobhunter.config.profile import load_profile
from indijobhunter.domain.items import RawItem, RemotePolicy, SourceFacts
from indijobhunter.reporting.inbox import PostgresInbox
from indijobhunter.runner import RunOptions, run_watch_pass_with_parameters
from indijobhunter.sinks.postgres_results import PostgresResultsSink

ROOT = Path(__file__).parent.parent

pytestmark = pytest.mark.database


@pytest.fixture
def client(database_url: str) -> TestClient:
    """The user has run their profile once."""
    profile = load_profile(ROOT / "profiles" / "example.profile.yaml")
    parameters = PostgresParameterStore(database_url)
    parameters.save_profile(profile)
    published = datetime.now(UTC)
    source = FakeSource(
        "free_work",
        [
            RawItem(
                source="free_work",
                native_id="101",
                url="https://www.free-work.com/fr/tech-it/jobs/101",
                published_at=published,
                title="Ingénieur IA Agents",
                text="Ingénieur IA Agents. Mission longue.",
                facts=SourceFacts(
                    remote_policy=RemotePolicy.FULL_REMOTE,
                    company="ACME",
                    locality="Lyon",
                    daily_rate_min=650,
                    skills=["Python"],
                ),
            )
        ],
    )
    run_watch_pass_with_parameters(
        parameters.load_run_parameters(),
        RunOptions(memory_in_database=True),
        llm=realistic_llm(profile),
        sources=[source],
        extra_sinks=[PostgresResultsSink(database_url, "manual")],
    )
    services = api_services(
        parameters, inbox=PostgresInbox(database_url), build_llm=lambda settings: DRAFT_LLM
    )
    return TestClient(create_app(services))


def _draft(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
    """The AI's draft, which says the note it was given."""
    note = str(messages[1].content).split("<note>\n", 1)[1].split("\n</note>", 1)[0]
    return ApplicationDraftOutput(draft=f"Bonjour,\n\n{note}\n\nAlex", gaps=["Kubernetes"])


def _cv(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
    """The AI's CV, its headline the note it was given."""
    note = str(messages[1].content).split("<note>\n", 1)[1].split("\n</note>", 1)[0]
    return CvTailoringOutput(
        headline=note or "AI engineer",
        summary="Builds agents.",
        positions=[
            TailoredPosition(
                position=1,
                role="Freelance AI engineer",
                dates="Jan 2023 – Present",
                highlights=["Built a support triage agent handling 10k tickets per month"],
            )
        ],
        skills=["Python"],
        education=[],
        certifications=[],
        languages=["French"],
    )


DRAFT_LLM = ScriptedLLM({"application_draft": _draft, "cv_tailoring": _cv})


def test_the_inbox_lists_the_offers_to_review_with_what_decides(client: TestClient) -> None:
    inbox = client.get("/offers", headers=sign_in_headers()).json()
    [offer] = inbox["offers"]
    assert offer["score"] == 100
    assert offer["tracking"] == "to_review"
    assert offer["client"] == "ACME"
    assert offer["daily_rate_min"] == 650
    assert offer["daily_rate_currency"] == "EUR"
    assert offer["remote_policy"] == "full_remote"
    assert offer["location"] == "Lyon"  # apart from the work mode
    assert offer["sources"] == ["free_work"]
    counts = {"to_review": 1, "interested": 0, "applied": 0, "dismissed": 0, "archived": 0}
    assert inbox["counts"] == counts
    assert inbox["total"] == 1
    assert client.get("/offers?offset=1", headers=sign_in_headers()).json()["offers"] == []


def test_the_inbox_searches_the_title_company_location_skills_and_text(client: TestClient) -> None:
    def found(search: str) -> int:
        params = {"search": search}
        return client.get("/offers", params=params, headers=sign_in_headers()).json()["total"]

    assert found("ingenieur agents") == 1  # the title, accents ignored
    assert found("acme lyon") == 1  # the company and the location
    assert found("pyth") == 1  # a skill its source lists, from the start of the word
    assert found("mission longue") == 1  # the offer's text
    assert found("mission courte") == 0  # every word
    too_long = client.get("/offers", params={"search": "a" * 201}, headers=sign_in_headers())
    assert too_long.status_code == 422


def test_the_filters_limit_the_offers_and_count_their_choices(
    client: TestClient, database_url: str
) -> None:
    headers = sign_in_headers()
    inbox = client.get("/offers", params={"period": "24h"}, headers=headers).json()
    assert len(inbox["offers"]) == 1
    assert inbox["filter_counts"]["work_mode"]["full_remote"] == 1
    assert inbox["filter_counts"]["contract"]["unknown"] == 1
    assert inbox["filter_counts"]["country"] == [{"country": "unknown", "count": 1}]
    # The fake source states a daily rate, on Free-Work.
    assert inbox["filter_counts"]["pay"] == {"rate": 1, "fixed_price": 0, "unknown": 0}
    assert inbox["filter_counts"]["source"] == [{"source": "free_work", "count": 1}]
    paid = {"pay": "rate", "source": ["free_work", "codeur"]}
    assert len(client.get("/offers", params=paid, headers=headers).json()["offers"]) == 1
    fixed = client.get("/offers", params={"pay": "fixed_price"}, headers=headers).json()
    assert fixed["offers"] == []
    assert fixed["filter_counts"]["source"] == [{"source": "free_work", "count": 0}]
    three_days_ago = datetime.now(UTC) - timedelta(days=3)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            """
            update app.offers
            set published_at = %(when)s,
              offer = jsonb_set(offer, '{published_at}', to_jsonb(%(when)s::timestamptz))
            """,
            {"when": three_days_ago},
        )
    older = client.get("/offers", params={"period": "24h"}, headers=headers).json()
    assert older["offers"] == []
    assert older["counts"]["to_review"] == 0
    assert older["filter_counts"]["period"] == {"24h": 0, "7d": 1, "30d": 1}
    onsite = client.get("/offers", params={"work_mode": ["onsite", "hybrid"]}, headers=headers)
    assert onsite.json()["offers"] == []
    refused = client.get("/offers", params={"country": "France"}, headers=headers)
    assert refused.status_code == 422


def test_an_offer_found_today_is_new_until_its_user_opens_it(
    client: TestClient, database_url: str
) -> None:
    [offer] = client.get("/offers", headers=sign_in_headers()).json()["offers"]
    assert offer["is_new"] is True
    path = f"/offers/{offer['offer_id']}/opened"
    assert client.put(path, headers=sign_in_headers()).status_code == 204
    [opened] = client.get("/offers", headers=sign_in_headers()).json()["offers"]
    assert opened["is_new"] is False
    # A decision counts as opening it too.
    _set_offer(database_url, opened_at=None)
    tracking = {"status": "interested", "note": None}
    client.put(f"/offers/{offer['offer_id']}/tracking", json=tracking, headers=sign_in_headers())
    [decided] = client.get("/offers?tracking=interested", headers=sign_in_headers()).json()[
        "offers"
    ]
    assert decided["is_new"] is False
    assert client.put("/offers/nothing/opened", headers=sign_in_headers()).status_code == 404
    # An offer a run found yesterday is not new, opened or not.
    _set_offer(database_url, opened_at=None)
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "update app.runs set started_at = started_at - interval '1 day', "
            "finished_at = finished_at - interval '1 day'"
        )
    listed = client.get("/offers?tracking=interested", headers=sign_in_headers()).json()
    [yesterday] = listed["offers"]
    assert yesterday["is_new"] is False


@pytest.mark.parametrize("time_zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
def test_today_is_the_user_s_day(client: TestClient, database_url: str, time_zone: str) -> None:
    # 13 hours ago: the same day in one of these two zones, 26 hours apart, or in both, depending on
    # the time of day the test runs; what counts is that the inbox reads it in the user's zone.
    found = datetime.now(UTC) - timedelta(hours=13)
    _set_found(database_url, found)
    PostgresParameterStore(database_url).change_settings({"time_zone": time_zone})
    [offer] = client.get("/offers", headers=sign_in_headers()).json()["offers"]
    zone = ZoneInfo(time_zone)
    assert offer["is_new"] is (found.astimezone(zone).date() == datetime.now(zone).date())


def _set_found(database_url: str, when: datetime) -> None:
    """Move the runs back to `when`, as if they had found their offers then."""
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "update app.runs set started_at = %(when)s, finished_at = %(when)s", {"when": when}
        )


def _set_offer(database_url: str, **values: object) -> None:
    """Change the stored offers in place, as time or another score would."""
    assignments = ", ".join(f"{column} = %({column})s" for column in values)
    with psycopg.connect(database_url) as connection:
        connection.execute(f"update app.offers set {assignments}", values)


def test_an_offer_below_the_lowest_score_shown_is_hidden_until_decided(
    client: TestClient, database_url: str
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    _set_offer(database_url, score=45)  # under the default of 50
    hidden = client.get("/offers", headers=headers).json()
    assert hidden["offers"] == []
    assert hidden["counts"]["to_review"] == 0
    _set_offer(database_url, score=60)
    client.patch("/settings", json={"min_score_shown": 70}, headers=headers)
    assert client.get("/offers", headers=headers).json()["offers"] == []
    client.patch("/settings", json={"min_score_shown": 60}, headers=headers)
    assert len(client.get("/offers", headers=headers).json()["offers"]) == 1
    # Once decided on, an offer shows whatever its score.
    client.patch("/settings", json={"min_score_shown": 90}, headers=headers)
    path = f"/offers/{offer_id}/tracking"
    client.put(path, json={"status": "interested"}, headers=headers)
    kept = client.get("/offers?tracking=interested", headers=headers).json()
    assert [o["offer_id"] for o in kept["offers"]] == [offer_id]


def test_old_offers_leave_the_database_unless_applied_to(
    client: TestClient, database_url: str
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    _set_offer(database_url, published_at=datetime.now(UTC) - timedelta(days=59))
    assert delete_old_offers(database_url, 60) == 0
    _set_offer(database_url, published_at=datetime.now(UTC) - timedelta(days=61))
    path = f"/offers/{offer_id}"
    client.put(f"{path}/tracking", json={"status": "applied"}, headers=headers)
    assert delete_old_offers(database_url, 60) == 0  # the user applied: it stays
    client.put(f"{path}/archived", json={"archived": True}, headers=headers)
    assert delete_old_offers(database_url, 60) == 0  # archived, an application stays all the same
    client.put(f"{path}/tracking", json={"status": "interested"}, headers=headers)
    assert delete_old_offers(database_url, 60) == 1  # interested goes at the same age as the others
    assert client.get(path, headers=headers).status_code == 404


def test_an_offer_moves_to_the_archive_after_the_days_the_user_chose(
    client: TestClient, database_url: str
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"
    client.put(f"{path}/tracking", json={"status": "interested"}, headers=headers)
    # Published 20 days ago but found today: counted from when it was found, it stays current.
    _set_offer(database_url, published_at=datetime.now(UTC) - timedelta(days=20))
    current = client.get("/offers?tracking=interested", headers=headers).json()
    assert [o["offer_id"] for o in current["offers"]] == [offer_id]
    assert current["counts"]["archived"] == 0
    assert client.get(path, headers=headers).json()["summary"]["archived"] is False
    _set_found(database_url, datetime.now(UTC) - timedelta(days=5))
    assert client.get("/offers?tracking=interested", headers=headers).json()["offers"] != []
    settings = client.get("/settings", headers=headers).json()
    assert settings["archive_after_days"] == 15
    client.patch("/settings", json={"archive_after_days": 3}, headers=headers)
    moved = client.get("/offers?tracking=interested", headers=headers).json()
    assert moved["offers"] == []
    assert moved["counts"] == {
        "to_review": 0,
        "interested": 0,
        "applied": 0,
        "dismissed": 0,
        "archived": 1,
    }
    every_status = "tracking=to_review&tracking=interested&tracking=applied&tracking=dismissed"
    archive = client.get(f"/offers?{every_status}&archived=true", headers=headers).json()
    [archived] = archive["offers"]
    assert archived["offer_id"] == offer_id
    assert archived["tracking"] == "interested"  # the decision stays, for the triage summary too
    assert archived["archived"] is True
    assert client.get(path, headers=headers).json()["summary"]["archived"] is True
    # Only an application is archived by hand; every other offer goes on its own.
    refused = client.put(f"{path}/archived", json={"archived": False}, headers=headers)
    assert refused.status_code == 409
    too_long = {"archive_after_days": 16}
    assert client.patch("/settings", json=too_long, headers=headers).status_code == 422


def test_an_application_is_archived_by_hand_until_its_status_changes(
    client: TestClient, database_url: str
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"
    client.put(f"{path}/tracking", json={"status": "applied"}, headers=headers)
    _set_found(database_url, datetime.now(UTC) - timedelta(days=25))
    applied = client.get("/offers?tracking=applied", headers=headers).json()
    assert [o["offer_id"] for o in applied["offers"]] == [offer_id]  # never archived on its own
    archived = client.put(f"{path}/archived", json={"archived": True}, headers=headers).json()
    assert archived["status"] == "applied"
    assert archived["archived_at"] is not None
    assert client.get("/offers?tracking=applied", headers=headers).json()["offers"] == []
    in_archive = client.get("/offers?tracking=applied&archived=true", headers=headers).json()
    assert [o["offer_id"] for o in in_archive["offers"]] == [offer_id]
    # A note saved with the same status leaves it archived; another status takes it out.
    note = {"status": "applied", "note": "Interview on Monday"}
    kept = client.put(f"{path}/tracking", json=note, headers=headers).json()
    assert kept["archived_at"] is not None
    back = client.put(f"{path}/archived", json={"archived": False}, headers=headers).json()
    assert back["archived_at"] is None
    client.put(f"{path}/archived", json={"archived": True}, headers=headers)
    moved = client.put(f"{path}/tracking", json={"status": "interested"}, headers=headers).json()
    assert moved["archived_at"] is None
    assert (
        client.put("/offers/none/archived", json={"archived": True}, headers=headers).status_code
        == 404
    )


def test_a_decision_moves_the_offer_and_survives(client: TestClient) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"

    detail = client.get(path, headers=headers).json()
    assert detail["tracking"]["status"] == "to_review"
    assert detail["offer"]["score"]["criteria"]

    saved = client.put(
        f"{path}/tracking", json={"status": "interested", "note": "Call on Monday"}, headers=headers
    )
    assert saved.status_code == 200
    assert saved.json()["status"] == "interested"
    assert client.get(path, headers=headers).json()["tracking"]["note"] == "Call on Monday"

    inbox = client.get("/offers", headers=headers).json()
    assert inbox["offers"] == []
    assert inbox["counts"]["interested"] == 1
    kept = client.get("/offers?tracking=interested", headers=headers).json()
    assert [o["offer_id"] for o in kept["offers"]] == [offer_id]
    assert client.get(path, headers=headers).json()["tracking"]["status"] == "interested"


def test_a_decision_is_one_of_the_statuses_with_a_short_note(client: TestClient) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}/tracking"
    assert client.put(path, json={"status": "maybe"}, headers=headers).status_code == 422
    too_long = {"status": "interested", "note": "x" * 2001}
    assert client.put(path, json=too_long, headers=headers).status_code == 422


def test_a_dismissal_keeps_its_reason_until_the_status_changes(client: TestClient) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"

    saved = client.put(
        f"{path}/tracking", json={"status": "dismissed", "reason": "rate"}, headers=headers
    )
    assert saved.json()["reason"] == "rate"
    assert client.get(path, headers=headers).json()["tracking"]["reason"] == "rate"

    with_reason = {"status": "interested", "reason": "rate"}
    assert client.put(f"{path}/tracking", json=with_reason, headers=headers).status_code == 422
    unknown = {"status": "dismissed", "reason": "boring"}
    assert client.put(f"{path}/tracking", json=unknown, headers=headers).status_code == 422
    client.put(f"{path}/tracking", json={"status": "interested"}, headers=headers)
    assert client.get(path, headers=headers).json()["tracking"]["reason"] is None


def test_the_last_run_comes_from_the_database(client: TestClient) -> None:
    last = client.get("/last-run", headers=sign_in_headers()).json()
    assert last["state"] == "completed"
    assert last["summary"]["offers_by_status"] == {"qualified": 1}


def test_the_run_history_has_the_totals_and_the_average_score(
    client: TestClient, database_url: str
) -> None:
    [run] = client.get("/run-history", headers=sign_in_headers()).json()
    assert (run["trigger"], run["state"]) == ("manual", "completed")
    assert run["summary"]["offers_by_status"] == {"qualified": 1}
    offer = client.get("/offers", headers=sign_in_headers()).json()["offers"][0]
    assert run["summary"]["average_score"] == offer["score"]
    # Kept with the run: its offers leaving the database (the retention) leave it as it was.
    with psycopg.connect(database_url) as connection:
        connection.execute("delete from app.offers")
    [kept] = client.get("/run-history", headers=sign_in_headers()).json()
    assert kept["summary"]["average_score"] == offer["score"]
    over = client.get("/run-history?limit=101", headers=sign_in_headers())
    assert over.status_code == 422


def test_an_application_draft_is_written_on_request_and_kept_with_the_offer(
    client: TestClient,
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"
    assert client.get(path, headers=headers).json()["application_draft"] is None

    written = client.post(
        f"{path}/application-draft", json={"note": "My last mission"}, headers=headers
    )
    assert written.status_code == 200
    draft = written.json()
    assert draft["text"] == "Bonjour,\n\nMy last mission\n\nAlex"
    assert draft["gaps"] == ["Kubernetes"]
    assert client.get(path, headers=headers).json()["application_draft"] == draft

    # Changed by the user, it keeps its gaps; a new one replaces it.
    changed = client.put(f"{path}/application-draft", json={"text": " Hello "}, headers=headers)
    assert (changed.json()["text"], changed.json()["gaps"]) == ("Hello", ["Kubernetes"])
    again = client.post(f"{path}/application-draft", json={}, headers=headers).json()
    assert again["text"] == "Bonjour,\n\n\n\nAlex"

    # A blank text forgets it; written by hand, a draft has no gaps.
    assert (
        client.put(f"{path}/application-draft", json={"text": "  "}, headers=headers).json() is None
    )
    assert client.get(path, headers=headers).json()["application_draft"] is None
    by_hand = client.put(f"{path}/application-draft", json={"text": "Mine"}, headers=headers)
    assert by_hand.json()["gaps"] == []


def test_an_application_draft_needs_an_offer_and_short_texts(client: TestClient) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}/application-draft"
    for method in ("post", "put"):
        missing = client.request(
            method, "/offers/none/application-draft", json={"text": "x"}, headers=headers
        )
        assert missing.status_code == 404
    assert client.post(path, json={"note": "x" * 501}, headers=headers).status_code == 422
    too_long = {"text": "x" * (MAX_DRAFT_CHARS + 1)}
    assert client.put(path, json=too_long, headers=headers).status_code == 422


def test_a_tailored_cv_is_written_on_request_kept_with_the_offer_and_drawn(
    client: TestClient,
) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    path = f"/offers/{offer_id}"
    assert client.get(path, headers=headers).json()["tailored_cv"] is None
    assert client.get(f"{path}/cv.pdf", headers=headers).status_code == 404

    written = client.post(f"{path}/cv", json={"note": "Support agents"}, headers=headers)
    assert written.status_code == 200
    saved = written.json()
    assert saved["left_out"] == []
    cv = saved["cv"]
    assert cv["content"]["headline"] == "Support agents"
    assert cv["content"]["positions"][0]["company"] == "Self-employed"  # the profile's
    assert client.get(path, headers=headers).json()["tailored_cv"] == cv

    pdf = client.get(f"{path}/cv.pdf", headers=headers)
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
    assert "Alex%20Martin%20CV.pdf" in pdf.headers["content-disposition"]
    image = client.get(f"{path}/cv.png", headers=headers)
    assert (image.headers["content-type"], image.content[:4]) == ("image/png", b"\x89PNG")

    # Changed by the user, it is kept as changed; a null content forgets it.
    content = {**cv["content"], "headline": "Mine", "earlier": []}
    changed = client.put(f"{path}/cv", json={"content": content}, headers=headers).json()
    assert changed["cv"]["content"]["headline"] == "Mine"
    assert client.put(f"{path}/cv", json={"content": None}, headers=headers).json() is None
    assert client.get(path, headers=headers).json()["tailored_cv"] is None


def test_a_tailored_cv_needs_an_offer_and_a_content_that_fits_its_caps(client: TestClient) -> None:
    headers = sign_in_headers()
    offer_id = client.get("/offers", headers=headers).json()["offers"][0]["offer_id"]
    assert client.post("/offers/none/cv", json={}, headers=headers).status_code == 404
    assert client.put("/offers/none/cv", json={"content": {}}, headers=headers).status_code == 404
    path = f"/offers/{offer_id}/cv"
    assert client.post(path, json={"note": "x" * 501}, headers=headers).status_code == 422
    unknown = {"content": {"headline": "x", "photo": "me.png"}}
    assert client.put(path, json=unknown, headers=headers).status_code == 422
