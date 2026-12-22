"""The synthetic data of a demo instance (api/demo.py): a fictitious profile and its keywords,
three runs and the offers they qualified, some already triaged.

Everything is built from the app's own models and dated from the moment it is written, so the
data follows the code: a renamed field fails the type check and the tests before it reaches a
demo, and the inbox looks fresh after every reset. The person is the example profile's
(`profiles/example.profile.yaml`), the companies and offers are invented, and every link goes
to `example.com`, a domain reserved for examples: no real offer, company or person.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from langsmith import uuid7

from indijobhunter.analysis.application_draft import DraftAnswer
from indijobhunter.analysis.cv_tailoring import CvContent, CvPosition
from indijobhunter.analysis.scoring import (
    CriteriaRatingOutput,
    CriterionRating,
    build_score_result,
)
from indijobhunter.config.postgres_parameter_store import PROFILE_KEY
from indijobhunter.config.profile import Profile
from indijobhunter.dedup import offer_id_for
from indijobhunter.domain.items import (
    ApplicationQuestion,
    ContractType,
    ExtractedOffer,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    WorkMode,
    duration_of,
    workload_of,
)
from indijobhunter.domain.output import (
    Event,
    FilterStage,
    KeywordYield,
    OfferEvent,
    OfferStatus,
    QualifiedOffer,
    Requirement,
    RunSummary,
    TriageLearning,
)
from indijobhunter.domain.results import (
    EffortEstimate,
    RelevanceVerdict,
    StepCost,
    WorkModeStatus,
    WorkModeVerdict,
)
from indijobhunter.domain.triage import DismissalReason
from indijobhunter.reporting.inbox import TrackingStatus

DEMO_PROFILE = Profile.model_validate(
    {
        "identity": {
            "name": "Alex Martin",
            "title": "AI Automation Engineer",
            "summary": "Freelance engineer building LLM agents, retrieval pipelines and workflow "
            "automation for small and mid-size companies. Ships production systems, not demos.",
            "skills": ["Python", "LangGraph", "RAG", "MCP", "FastAPI", "PostgreSQL"],
            "experiences": [
                {
                    "role": "Freelance AI engineer",
                    "company": "Self-employed",
                    "location": "Lyon, France",
                    "start": "Jan 2023",
                    "end": "Present",
                    "description": "- Built a support triage agent handling 10k tickets per "
                    "month\n- Designed a document RAG platform for a legal-tech scale-up\n- "
                    "Wrote MCP servers that give assistants access to internal tools",
                },
                {
                    "role": "Backend engineer",
                    "company": "Northwind Analytics",
                    "location": "Lyon, France",
                    "start": "2019",
                    "end": "2022",
                    "description": "Python APIs and data pipelines for a reporting product, on "
                    "FastAPI and PostgreSQL.",
                },
                {
                    "role": "Junior developer",
                    "company": "Contoso Software",
                    "start": "2017",
                    "end": "2019",
                    "description": "Internal tools and test automation.",
                },
            ],
            "languages": ["fr", "en"],
        },
        "cv": {
            "email": "alex.martin@example.com",
            "location": "Lyon, France",
            "links": ["github.com/alex-martin-example"],
            "education": ["MSc Computer Science, Example University, 2015 - 2017"],
        },
        "looking_for": "Missions where I build AI agents, RAG systems, MCP servers or business "
        "automations for companies.",
        "avoid": "Level-1 support, legacy maintenance without AI.",
        "title_exclusions": ["Testeur"],
        "contract_types": ["freelance"],
        "durations": ["short", "intermediate", "long"],
        "min_project_budget": 1000,
        "min_daily_rate": 550,
        "work_mode": {
            "accepted": ["full_remote"],
            "countries": ["FR", "150"],
            "residence_country": "FR",
            "time_zones": {"from_utc_offset": -1, "to_utc_offset": 3},
        },
    }
)
DEMO_KEYWORDS = [
    "intelligence artificielle",
    "LLM",
    "IA générative",
    "AI agents",
    "RAG",
    "LangGraph",
    "LangChain",
    "automatisation",
    "n8n",
]

# A placeholder in place of a model's name: an offer's costs are never shown, and a real name would
# date as models change.
_DEMO_MODEL = "demo/model"


@dataclass(frozen=True)
class DemoOffer:
    """One invented offer, in the few words that make it differ from the others; `offer()` turns
    it into the record a run would have written."""

    source: str
    native_id: str
    title: str
    client: str
    text: str
    language: str
    keywords: list[str]
    # How many hours before its run the source published it.
    published_hours_before: int
    # The four criteria of the score (analysis/criteria.py), 0 to 10, each with its explanation.
    ratings: dict[str, tuple[int, str]]
    justification: str
    relevance: tuple[int, str]
    location: str | None = None
    country: str | None = None
    remote_policy: RemotePolicy = RemotePolicy.FULL_REMOTE
    remote_regions: list[str] = field(default_factory=list)
    daily_rate: tuple[float, float] | None = None
    hourly_rate: tuple[float, float, str] | None = None
    budget: tuple[float, float] | None = None
    # A fixed price's estimated days of work (`EffortEstimate`), with what was counted.
    effort_days: tuple[float, float, str] | None = None
    duration_months: float | None = None
    duration_text: str | None = None
    # The days a week the text states, which `workload_of` buckets.
    days_a_week: float | None = None
    stack: list[str] = field(default_factory=list)
    contract_types: list[ContractType] = field(default_factory=lambda: [ContractType.FREELANCE])
    # A copy of the same offer found on another source, merged into it.
    also_on: str | None = None
    unconfirmed: list[Requirement] = field(default_factory=list)
    # Where one applies, when not on the offer's page, and the questions of the site's form.
    apply_url: str | None = None
    application_questions: list[ApplicationQuestion] = field(default_factory=list)

    def url(self, source: str) -> str:
        return f"https://example.com/demo/{source}/{self.native_id}"

    def offer(self, run_id: str, run_started_at: datetime) -> QualifiedOffer:
        published_at = run_started_at - timedelta(hours=self.published_hours_before)
        candidate = OfferCandidate(
            candidate_id=f"{self.source}:{self.native_id}",
            source=self.source,
            native_id=self.native_id,
            url=self.url(self.source),
            published_at=published_at,
            title=self.title,
            text=self.text,
            facts=SourceFacts(
                company=self.client,
                language=self.language,
                apply_url=self.apply_url,
                application_questions=self.application_questions,
            ),
            keywords=self.keywords,
        )
        sources = [self.source] + ([self.also_on] if self.also_on else [])
        ratings = [
            CriterionRating(criterion_id=criterion, explanation=explanation, rating=rating)
            for criterion, (rating, explanation) in self.ratings.items()
        ]
        score = build_score_result(
            CriteriaRatingOutput(ratings=ratings, justification=self.justification)
        )
        uncertain = "work_mode" in self.unconfirmed
        return QualifiedOffer(
            offer_id=offer_id_for(candidate),
            run_id=run_id,
            title=self.title,
            published_at=published_at,
            sources=sources,
            urls_by_source={source: self.url(source) for source in sources},
            candidate=candidate,
            status=OfferStatus.QUALIFIED,
            relevance=RelevanceVerdict(
                rating=self.relevance[0],
                reason=self.relevance[1],
                passed=True,
                read_full_text=False,
            ),
            extracted=self._extracted(),
            work_mode=WorkModeVerdict(
                status=WorkModeStatus.UNCERTAIN if uncertain else WorkModeStatus.KEPT,
                missing=["remote_policy"] if uncertain else [],
                explanation="The offer does not say where the work is done."
                if uncertain
                else "Fully remote, which you accept.",
            ),
            effort=self._effort(),
            score=score,
            unconfirmed_requirements=self.unconfirmed,
            costs=[
                StepCost(step=step, model=_DEMO_MODEL, cost_usd=cost)
                for step, cost in (("relevance", 0.0002), ("extract", 0.0004), ("score", 0.0003))
            ],
        )

    def _extracted(self) -> ExtractedOffer:
        daily = self.daily_rate
        hourly = self.hourly_rate
        budget = self.budget
        months = self.duration_months
        return ExtractedOffer(
            client=self.client,
            budget_text=f"{budget[1]:.0f} €" if budget else None,
            duration_text=self.duration_text,
            duration_months=months,
            duration=duration_of(months) if months is not None else None,
            days_a_week=self.days_a_week,
            workload=workload_of(self.days_a_week) if self.days_a_week else None,
            language=self.language,
            location_text=self.location,
            daily_rate_min=daily[0] if daily else None,
            daily_rate_max=daily[1] if daily else None,
            daily_rate_currency="EUR" if daily else None,
            hourly_rate_min=hourly[0] if hourly else None,
            hourly_rate_max=hourly[1] if hourly else None,
            hourly_rate_currency=hourly[2] if hourly else None,
            budget_min=budget[0] if budget else None,
            budget_max=budget[1] if budget else None,
            budget_currency="EUR" if budget else None,
            stack=self.stack,
            contract_types=self.contract_types,
            work_mode=WorkMode(
                remote_policy=RemotePolicy.UNKNOWN
                if "work_mode" in self.unconfirmed
                else self.remote_policy,
                country=self.country,
                remote_regions=self.remote_regions,
            ),
        )

    def _effort(self) -> EffortEstimate | None:
        if self.effort_days is None:
            return None
        low, high, counted = self.effort_days
        return EffortEstimate(counted=counted, effort_days_min=low, effort_days_max=high)


def _ratings(
    work: int, skills: int, role: int, clarity: int, why: list[str]
) -> dict[str, tuple[int, str]]:
    """The four criteria's ratings, in their order, each with its sentence."""
    criteria = ("work_fit", "skills_fit", "role_fit", "clarity")
    return dict(zip(criteria, zip((work, skills, role, clarity), why, strict=True), strict=True))


# The questions Free-Work's form asks for one offer, which its draft answers.
_FW_20481_QUESTIONS = [
    ApplicationQuestion(
        text="Avez-vous déjà mis en production un assistant RAG ?",
        choices=["Oui", "Non"],
    ),
    ApplicationQuestion(
        text="Décrivez un projet RAG que vous avez mené.",
    ),
    ApplicationQuestion(text="Êtes-vous d'accord avec le TJM proposé ?", choices=["Oui", "Non"]),
]

# The offers of each run, oldest run first. French offers on the French boards, English ones on
# the international ones, as the sources list them.
_OLDEST_RUN = [
    DemoOffer(
        source="free_work",
        native_id="fw-20481",
        title="Développeur IA générative - RAG documentaire (H/F)",
        client="Velorn Assurances",
        text="Velorn Assurances, assureur de taille moyenne, cherche un freelance pour concevoir "
        "un assistant qui répond aux gestionnaires à partir des conditions générales et des "
        "avenants des contrats. Vous construirez la chaîne d'indexation, la recherche hybride et "
        "l'évaluation des réponses, avec l'équipe data interne. Stack : Python, LangChain, "
        "PostgreSQL avec pgvector. Mission à temps plein en full remote, démarrage sous deux "
        "semaines.",
        language="fr",
        keywords=["RAG", "IA générative"],
        published_hours_before=9,
        location="Lyon",
        country="FR",
        daily_rate=(600, 700),
        duration_months=6,
        duration_text="6 mois renouvelables",
        days_a_week=5,
        stack=["Python", "LangChain", "PostgreSQL", "pgvector"],
        also_on="linkedin",
        relevance=(9, "A document RAG assistant, the core of what you look for."),
        ratings=_ratings(
            9,
            8,
            8,
            9,
            [
                "You would build a RAG assistant over contracts, exactly the work you look for.",
                "Python, LangChain and PostgreSQL match your skills; pgvector is close to them.",
                "A senior freelance builder role, in line with your title and experiences.",
                "Client, work, stack, duration and rate are all stated.",
            ],
        ),
        justification="A strong fit: a production RAG platform close to one you designed, fully "
        "remote, at your rate.",
        application_questions=_FW_20481_QUESTIONS,
    ),
    DemoOffer(
        source="collective",
        native_id="co-7731",
        title="Freelance AI agent engineer - customer support triage",
        client="Kastrel Logistics",
        text="Kastrel Logistics ships parcels across Europe and receives about 8,000 support "
        "emails a week. We want an agent that reads each request, pulls the shipment's status "
        "from our API, drafts the answer and routes the hard cases to a human. You will own the "
        "agent end to end: LangGraph, tool calls to our internal APIs, evaluation on past "
        "tickets, and the rollout. Remote, in English, three months to start.",
        language="en",
        keywords=["AI agents", "LangGraph"],
        published_hours_before=14,
        country="150",
        remote_regions=["150"],
        daily_rate=(650, 750),
        duration_months=3,
        duration_text="3 months, likely extended",
        stack=["Python", "LangGraph", "REST APIs"],
        relevance=(9, "A support triage agent, as the one you built."),
        ratings=_ratings(
            10,
            9,
            8,
            8,
            [
                "A support triage agent built end to end is precisely what you look for.",
                "LangGraph and API tool calls are your core skills.",
                "Owning an agent from design to rollout suits your experience.",
                "Volumes, work, stack and duration are clear; the rate is stated.",
            ],
        ),
        justification="Close to your best experience, with a clear scope and a good rate.",
    ),
    DemoOffer(
        source="linkedin",
        native_id="li-4103398",
        title="Senior LLM Engineer (freelance) - legal contract review",
        client="Quillfern Legal",
        text="Quillfern Legal builds review tools for in-house legal teams. We are looking for "
        "a freelance LLM engineer to design a clause extraction and risk-flagging pipeline over "
        "contracts in French and English, with citations back to the source text. You will work "
        "with two lawyers and our CTO. Full remote within Europe.",
        language="en",
        keywords=["LLM", "RAG"],
        published_hours_before=20,
        country="150",
        remote_regions=["150"],
        daily_rate=(500, 550),
        duration_months=4,
        duration_text="4 months",
        stack=["Python", "LLM APIs"],
        relevance=(8, "LLM extraction over contracts, related to your legal-tech work."),
        ratings=_ratings(
            8,
            7,
            8,
            8,
            [
                "Extraction with citations is the kind of LLM system you build.",
                "Python and LLM APIs match; the offer names little else.",
                "A senior engineer role close to your legal-tech experience.",
                "The work and team are clear; the rate is at the bottom of your range.",
            ],
        ),
        justification="Interesting work close to your legal-tech experience, at the bottom of "
        "your rate.",
    ),
    DemoOffer(
        source="freelancermap",
        native_id="fm-2841107",
        title="LLM-Entwickler (Remote) - Produktdaten mit KI anreichern",
        client="Tessaline Retail",
        text="Tessaline Retail, an online retailer, needs a developer to enrich 40,000 product "
        "sheets with generated descriptions and attributes, checked against the supplier data. "
        "The work is mostly prompt design, batch processing and quality checks; English is the "
        "working language. Remote, two months.",
        language="en",
        keywords=["LLM"],
        published_hours_before=5,
        country="150",
        remote_regions=["150"],
        daily_rate=(560, 620),
        duration_months=2,
        duration_text="2 months",
        stack=["Python", "OpenAI API", "Pandas"],
        relevance=(6, "LLM batch processing, less about agents than you prefer."),
        ratings=_ratings(
            5,
            6,
            7,
            8,
            [
                "Batch generation is LLM work, but no agent, retrieval or automation to build.",
                "Python fits; the rest is data processing.",
                "The level suits you, the role is narrower than your profile.",
                "Volume, work, duration and rate are stated.",
            ],
        ),
        justification="A clear, well-paid mission, but further from the agents and automations "
        "you look for.",
    ),
    DemoOffer(
        source="codeur",
        native_id="cd-519284",
        title="Automatiser la qualification des leads avec n8n et un LLM",
        client="Gwenvael Habitat",
        text="Agence immobilière avec quatre agences, nous recevons des demandes par le site, "
        "les portails et les emails. Nous voulons un workflow n8n qui centralise les demandes, "
        "les qualifie avec un LLM (budget, secteur, urgence) et les envoie au bon agent dans "
        "notre CRM. Budget 3 500 à 4 000 €, livraison en trois semaines.",
        language="fr",
        keywords=["n8n", "automatisation"],
        published_hours_before=11,
        country="FR",
        budget=(3500, 4000),
        effort_days=(5, 7, "the workflow, the CRM integration and the LLM's qualification"),
        duration_months=0.75,
        duration_text="3 semaines",
        stack=["n8n", "LLM APIs", "CRM"],
        unconfirmed=["work_mode"],
        relevance=(8, "A business automation with n8n and an LLM, as you look for."),
        ratings=_ratings(
            8,
            7,
            7,
            7,
            [
                "A business automation with an LLM at its heart is work you look for.",
                "n8n and LLM APIs match your skills; the CRM is unnamed.",
                "A small freelance project, below your usual scope but in your trade.",
                "Budget, deadline and expected result are stated; the CRM is not.",
            ],
        ),
        justification="A short automation project, worth about your daily rate over its "
        "estimated days.",
    ),
    DemoOffer(
        source="welcome_to_the_jungle",
        native_id="wttj-halvarde-assistant",
        title="Freelance - Assistant IA interne pour les équipes techniques",
        client="Halvarde Énergie",
        text="Halvarde Énergie exploite des parcs éoliens et solaires. Nos équipes de "
        "maintenance cherchent l'information dans des milliers de procédures et de rapports. "
        "Nous voulons un assistant conversationnel branché sur ces documents et sur notre GMAO, "
        "avec un serveur MCP pour l'outillage interne. Mission en télétravail complet.",
        language="fr",
        keywords=["intelligence artificielle", "RAG"],
        published_hours_before=16,
        country="FR",
        daily_rate=(620, 680),
        duration_months=5,
        duration_text="5 mois",
        stack=["Python", "MCP", "RAG"],
        relevance=(9, "A RAG assistant with an MCP server, exactly your skills."),
        ratings=_ratings(
            9,
            9,
            8,
            8,
            [
                "A document assistant with an MCP server is exactly the work you look for.",
                "RAG and MCP are both in your skills.",
                "A freelance builder role suited to your experience.",
                "Sector, work, tools and duration are stated.",
            ],
        ),
        justification="Very close to what you look for, in an industrial setting with clear needs.",
    ),
]

_YESTERDAY_RUN = [
    DemoOffer(
        source="free_work",
        native_id="fw-20977",
        title="Consultant IA - automatisation de la conformité (n8n, LLM)",
        client="Orvanne Banque Privée",
        text="Banque privée, nous voulons automatiser la préparation des dossiers de conformité "
        ": collecte des pièces, contrôle de cohérence par un LLM, et alertes aux conseillers. "
        "Vous travaillerez avec la direction de la conformité et l'équipe IT. Stack attendue : "
        "n8n auto-hébergé, Python, un LLM hébergé en Europe. Télétravail complet.",
        language="fr",
        keywords=["automatisation", "n8n"],
        published_hours_before=7,
        country="FR",
        daily_rate=(650, 750),
        duration_months=6,
        duration_text="6 mois",
        stack=["n8n", "Python", "LLM APIs"],
        relevance=(8, "Compliance automation with n8n and an LLM."),
        ratings=_ratings(
            8,
            8,
            7,
            9,
            [
                "Automating a compliance process with an LLM is work you look for.",
                "n8n and Python match your skills.",
                "A consultant role; the banking setting asks for some domain knowledge.",
                "Process, tools, team and duration are all stated.",
            ],
        ),
        justification="A well-defined automation mission at a high rate, in a demanding sector.",
    ),
    DemoOffer(
        source="linkedin",
        native_id="li-4108812",
        title="MCP server developer - connect our SaaS to AI assistants",
        client="Mirelune Studio",
        text="Mirelune Studio makes planning software for agencies. We want our product to be "
        "usable from AI assistants: an MCP server exposing projects, timesheets and invoices, "
        "with authentication and clear tool descriptions, then a small agent demo for our "
        "customers. Contract, remote, about six weeks.",
        language="en",
        keywords=["AI agents", "LLM"],
        published_hours_before=4,
        daily_rate=(580, 650),
        duration_months=1.5,
        duration_text="about 6 weeks",
        stack=["TypeScript", "MCP", "OAuth"],
        unconfirmed=["work_mode"],
        relevance=(9, "Building an MCP server, one of your skills."),
        ratings=_ratings(
            9,
            7,
            8,
            7,
            [
                "Building an MCP server and an agent demo is work you look for.",
                "MCP matches; the offer asks for TypeScript where you list Python.",
                "A hands-on builder role suited to you.",
                "The work and duration are clear; the work mode is not stated.",
            ],
        ),
        justification="A short, focused MCP mission; check the work mode and the TypeScript "
        "expectation.",
    ),
    DemoOffer(
        source="himalayas",
        native_id="hm-astrelle-ai-contract",
        title="AI Engineer (Contract) - Evaluation and observability",
        client="Astrelle Mobility",
        text="Astrelle Mobility runs a ride-sharing assistant used by 200,000 riders. We need "
        "a contractor to set up the evaluation of our LLM features: datasets from production "
        "traces, automated judges, regression tests in CI, and dashboards. Remote within "
        "European time zones.",
        language="en",
        keywords=["LLM", "LangChain"],
        published_hours_before=12,
        country="150",
        remote_regions=["150"],
        daily_rate=(600, 700),
        duration_months=3,
        duration_text="3 months",
        stack=["Python", "LangSmith", "pytest"],
        relevance=(7, "LLM evaluation, adjacent to building agents."),
        ratings=_ratings(
            7,
            7,
            8,
            8,
            [
                "Evaluation of LLM features is close to, but not quite, building agents.",
                "Python fits; LangSmith and test tooling are near your stack.",
                "A senior contractor role suited to your level.",
                "Scale, work, tools and time zones are stated.",
            ],
        ),
        justification="A good mission to deepen evaluation skills, a little aside from what you "
        "build.",
    ),
    DemoOffer(
        source="upwork",
        native_id="up-021789",
        title="Build a LangGraph agent to process supplier invoices",
        client="An accounting firm in Ireland",
        text="We are a 30-person accounting firm. We need an agent that reads supplier invoices "
        "(PDF and email), extracts the fields, checks them against purchase orders in our "
        "accounting software and asks a human when something does not match. Python and "
        "LangGraph preferred. Ongoing work, about 20 hours a week.",
        language="en",
        keywords=["LangGraph", "AI agents"],
        published_hours_before=3,
        country="IE",
        hourly_rate=(75, 90, "USD"),
        duration_months=3,
        duration_text="1 to 3 months",
        days_a_week=2.5,
        stack=["Python", "LangGraph", "PDF parsing"],
        relevance=(9, "An invoice-processing agent in LangGraph."),
        ratings=_ratings(
            9,
            9,
            7,
            6,
            [
                "An agent with a human in the loop is exactly the work you look for.",
                "Python and LangGraph are your skills.",
                "The level suits you; part-time hours are less than a full mission.",
                "The work is clear; the accounting software is not named.",
            ],
        ),
        justification="A good agent project, part-time and paid by the hour.",
    ),
    DemoOffer(
        source="collective",
        native_id="co-7802",
        title="Lead développeur IA - plateforme d'aide aux devoirs",
        client="Lysandre Éducation",
        text="Lysandre Éducation propose du soutien scolaire en ligne. Nous voulons un tuteur "
        "IA qui guide l'élève sans donner la réponse, avec des garde-fous, un suivi des "
        "progrès et un tableau de bord pour les parents. Vous serez le référent technique de "
        "l'IA, avec deux développeurs. Full remote.",
        language="fr",
        keywords=["IA générative", "LangGraph"],
        published_hours_before=18,
        country="FR",
        daily_rate=(550, 600),
        duration_months=8,
        duration_text="8 mois",
        stack=["Python", "LangGraph", "React"],
        relevance=(8, "An AI tutor built as an agent, with a lead role."),
        ratings=_ratings(
            8,
            8,
            7,
            8,
            [
                "Building a guided AI tutor as an agent is work you look for.",
                "Python and LangGraph match; React is the team's part.",
                "A lead role, a step above building alone.",
                "Product, team, duration and rate are stated.",
            ],
        ),
        justification="A long mission with a lead role, at your minimum rate.",
    ),
]

_LATEST_RUN = [
    DemoOffer(
        source="linkedin",
        native_id="li-4111093",
        title="Freelance AI Agents Engineer - maintenance report analysis",
        client="Corvane Industries",
        text="Corvane Industries runs production lines in four countries. We want agents that "
        "read our maintenance reports, spot recurring failures and suggest actions to site "
        "managers. You design the architecture with LangGraph, connect our SQL databases and "
        "evaluate the quality of the suggestions. Fully remote, with an occasional visit to a "
        "site.",
        language="en",
        keywords=["AI agents", "LangGraph"],
        published_hours_before=6,
        country="FR",
        daily_rate=(650, 720),
        duration_months=6,
        duration_text="6 months",
        stack=["Python", "LangGraph", "SQL"],
        relevance=(9, "Agents in LangGraph over industrial data."),
        ratings=_ratings(
            9,
            9,
            8,
            8,
            [
                "Designing LangGraph agents over maintenance reports is work you look for.",
                "Python, LangGraph and SQL are your skills.",
                "An architect and builder role suited to your experience.",
                "Data, work, stack and duration are stated.",
            ],
        ),
        justification="An excellent fit: agents in production on real data, at a good rate.",
    ),
    DemoOffer(
        source="linkedin",
        native_id="li-4111057",
        title="Freelance AI Automation Engineer - newsroom workflows",
        client="Pivenne Media",
        text="Pivenne Media publishes regional news in three languages. We want to automate "
        "the newsroom's routine work: summaries of agency dispatches, translation drafts, "
        "tagging and the newsletter, with editors approving every output. Remote, Europe, "
        "four months.",
        language="en",
        keywords=["automatisation", "LLM"],
        published_hours_before=2,
        country="150",
        remote_regions=["150"],
        daily_rate=(600, 650),
        duration_months=4,
        duration_text="4 months",
        stack=["Python", "n8n", "LLM APIs"],
        relevance=(8, "Workflow automation with LLMs and human approval."),
        ratings=_ratings(
            8,
            8,
            9,
            8,
            [
                "Automating editorial workflows with LLMs is work you look for.",
                "Python, n8n and LLM APIs match your skills.",
                "The title is yours, word for word.",
                "Work, languages, duration and rate are stated.",
            ],
        ),
        justification="A clear automation mission matching your title, with editors in the loop.",
    ),
    DemoOffer(
        source="free_work",
        native_id="fw-21290",
        title="Ingénieur LLM / RAG - assistant pour les équipes de soin",
        client="Brumelle Santé",
        text="Brumelle Santé, éditeur de logiciels pour les cliniques, veut aider les "
        "soignants à retrouver les protocoles et les consignes de leur établissement. Vous "
        "construirez la recherche documentaire, la génération de réponses sourcées et leur "
        "évaluation, dans un hébergement de données de santé. Télétravail complet.",
        language="fr",
        keywords=["RAG", "LLM"],
        published_hours_before=9,
        country="FR",
        daily_rate=(600, 680),
        duration_months=6,
        duration_text="6 mois",
        stack=["Python", "RAG", "PostgreSQL"],
        relevance=(9, "A sourced RAG assistant, close to your experience."),
        ratings=_ratings(
            8,
            7,
            8,
            7,
            [
                "A RAG assistant with sourced answers is work you look for.",
                "Python, RAG and PostgreSQL match; certified health-data hosting is new to you.",
                "A builder role suited to your experience.",
                "The product and work are stated; the hosting provider is not named.",
            ],
        ),
        justification="A good fit in a regulated sector, fully remote; ask about the health-data "
        "hosting.",
    ),
    DemoOffer(
        source="welcome_to_the_jungle",
        native_id="wttj-sabliere-agents",
        title="Mission freelance - Plateforme d'agents IA pour un groupe de distribution",
        client="Sablière Conseil",
        text="Pour un client grand compte de la distribution, Sablière Conseil cherche un "
        "freelance pour industrialiser une plateforme d'agents : orchestration, outils métiers, "
        "observabilité et passage à l'échelle. Vous rejoindrez une équipe de six personnes. "
        "Rythme et lieu à définir avec le client.",
        language="fr",
        keywords=["AI agents", "intelligence artificielle"],
        published_hours_before=13,
        country="FR",
        daily_rate=(580, 640),
        duration_months=12,
        duration_text="12 mois",
        stack=["Python", "LangGraph", "Kubernetes"],
        unconfirmed=["work_mode"],
        relevance=(7, "An agent platform for a client, through a consulting firm."),
        ratings=_ratings(
            8,
            7,
            7,
            5,
            [
                "Industrialising an agent platform is work you look for.",
                "Python and LangGraph match; Kubernetes is beyond your listed skills.",
                "A team role at a large client, through an intermediary.",
                "The end client is unnamed and the work mode is left to define.",
            ],
        ),
        justification="Interesting work, but the client and the work mode are unclear: check "
        "both before applying.",
    ),
    DemoOffer(
        source="free_work",
        native_id="fw-21302",
        title="Développeur Python IA - chatbot de support client",
        client="Ferbel Télécom",
        text="Opérateur régional, nous voulons faire évoluer notre chatbot de support : "
        "reprise des scénarios existants, ajout d'un LLM pour les questions ouvertes et d'une "
        "base de connaissances. Vous travaillerez avec l'équipe du service client. Télétravail "
        "complet, trois jours par semaine.",
        language="fr",
        keywords=["LLM", "IA générative"],
        published_hours_before=4,
        country="FR",
        daily_rate=(500, 560),
        duration_months=3,
        duration_text="3 mois, 3 jours par semaine",
        stack=["Python", "LLM APIs"],
        relevance=(6, "A support chatbot, partly maintenance of existing scenarios."),
        ratings=_ratings(
            6,
            7,
            6,
            7,
            [
                "Adding an LLM to a chatbot is close to your work, partly maintenance.",
                "Python and LLM APIs match.",
                "A developer role, below your profile's level.",
                "The work and conditions are stated.",
            ],
        ),
        justification="A modest mission, part-time and partly legacy work, at the bottom of "
        "your rate.",
    ),
]


@dataclass(frozen=True)
class DemoRun:
    """One run of the demo: when it went, how long it took and what it cost, what it collected
    per source, where the offers it did not keep stopped, and the offers it qualified. Each run's
    figures differ, within the range a real run of this profile reaches (docs/README.md, "A run
    in numbers"), so History reads as it would."""

    days_ago: int
    # The time of day, in UTC, its run ended, on its own day, as a run started by hand goes at
    # another time each day; None for the latest, which ended shortly before the reset.
    ended_at: time | None
    # How long each step took, in seconds, and the run's whole length, a little over their sum.
    step_seconds: dict[str, int]
    # The models' bill per step, in dollars; no triage summary while too few offers were triaged.
    cost_by_step: dict[str, float]
    items_by_source: dict[str, int]
    stopped_by_step: dict[str, dict[str, int]]
    merged: int
    offers: list[DemoOffer]


DEMO_RUNS = (
    DemoRun(
        days_ago=2,
        ended_at=time(17, 4),
        step_seconds={
            "summarize_triage": 1,
            "collect_offers": 301,
            "pre_filter_offers": 1,
            "rate_relevance": 118,
            "fetch_offer_details": 236,
            "qualify_offer": 171,
        },
        cost_by_step={"relevance": 0.033, "extract": 0.013, "score": 0.037},
        items_by_source={
            "linkedin": 142,
            "free_work": 96,
            "freelancermap": 41,
            "himalayas": 33,
            "upwork": 30,
            "welcome_to_the_jungle": 24,
            "collective": 18,
            "codeur": 15,
        },
        stopped_by_step={
            "pre_filter_offers": {
                FilterStage.TITLE: 9,
                FilterStage.LANGUAGE: 7,
                FilterStage.WORK_MODE: 21,
                FilterStage.CONTRACT: 12,
            },
            "rate_relevance": {FilterStage.RELEVANCE: 74},
            "qualify_offer": {
                FilterStage.WORK_MODE: 6,
                FilterStage.DAILY_RATE: 5,
                FilterStage.SCORE: 9,
            },
        },
        merged=14,
        offers=_OLDEST_RUN,
    ),
    DemoRun(
        days_ago=1,
        ended_at=time(13, 5),
        step_seconds={
            "summarize_triage": 4,
            "collect_offers": 162,
            "pre_filter_offers": 1,
            "rate_relevance": 71,
            "fetch_offer_details": 118,
            "qualify_offer": 129,
        },
        cost_by_step={
            "triage_summary": 0.002,
            "relevance": 0.022,
            "extract": 0.009,
            "score": 0.025,
        },
        items_by_source={
            "linkedin": 131,
            "free_work": 88,
            "freelancermap": 37,
            "himalayas": 29,
            "upwork": 27,
            "welcome_to_the_jungle": 21,
            "collective": 16,
            "codeur": 12,
        },
        stopped_by_step={
            "pre_filter_offers": {
                FilterStage.TITLE: 6,
                FilterStage.LANGUAGE: 4,
                FilterStage.WORK_MODE: 15,
                FilterStage.CONTRACT: 8,
            },
            "rate_relevance": {FilterStage.RELEVANCE: 41},
            "qualify_offer": {
                FilterStage.WORK_MODE: 3,
                FilterStage.DAILY_RATE: 4,
                FilterStage.FIXED_PRICE_RATE: 1,
                FilterStage.SCORE: 6,
            },
        },
        merged=9,
        offers=_YESTERDAY_RUN,
    ),
    DemoRun(
        days_ago=0,
        ended_at=None,
        step_seconds={
            "summarize_triage": 5,
            "collect_offers": 248,
            "pre_filter_offers": 1,
            "rate_relevance": 96,
            "fetch_offer_details": 140,
            "qualify_offer": 152,
        },
        cost_by_step={
            "triage_summary": 0.002,
            "relevance": 0.028,
            "extract": 0.010,
            "score": 0.031,
        },
        items_by_source={
            "linkedin": 128,
            "free_work": 91,
            "freelancermap": 35,
            "himalayas": 31,
            "upwork": 25,
            "welcome_to_the_jungle": 22,
            "collective": 14,
            "codeur": 13,
        },
        stopped_by_step={
            "pre_filter_offers": {
                FilterStage.TITLE: 5,
                FilterStage.LANGUAGE: 6,
                FilterStage.WORK_MODE: 17,
                FilterStage.CONTRACT: 9,
            },
            "rate_relevance": {FilterStage.RELEVANCE: 38},
            "qualify_offer": {
                FilterStage.WORK_MODE: 2,
                FilterStage.DAILY_RATE: 3,
                FilterStage.SCORE: 5,
            },
        },
        merged=11,
        offers=_LATEST_RUN,
    ),
)
# How long before the reset the latest run ended, but never before midnight UTC, the demo's day:
# its offers are new today whenever the reset happens.
_LATEST_RUN_ENDED_MINUTES_AGO = 15
# What a run spends beyond its steps' seconds: planning, writing its results.
_RUN_OVERHEAD_SECONDS = 9


@dataclass(frozen=True)
class WrittenRun:
    """A demo run as its output receives it: its summary and the offers it qualified."""

    summary: RunSummary
    offers: list[QualifiedOffer]

    def events(self) -> list[Event]:
        """The events of the run's offers, as its output receives them."""
        return [
            OfferEvent(
                run_id=self.summary.run_id,
                profile_key=self.summary.profile_key,
                emitted_at=self.summary.finished_at,
                type="offer_qualified",
                offer=offer,
            )
            for offer in self.offers
        ]


def demo_runs(now: datetime) -> list[WrittenRun]:
    """The demo's runs, oldest first, dated back from `now`, each with its qualified offers."""
    midnight = datetime.combine(now.astimezone(UTC).date(), time.min, tzinfo=UTC)
    latest_ended_at = max(now - timedelta(minutes=_LATEST_RUN_ENDED_MINUTES_AGO), midnight)
    return [_written(run, latest_ended_at) for run in DEMO_RUNS]


def _written(run: DemoRun, latest_ended_at: datetime) -> WrittenRun:
    if run.ended_at is None:
        finished_at = latest_ended_at
    else:
        day = latest_ended_at.date() - timedelta(days=run.days_ago)
        finished_at = datetime.combine(day, run.ended_at, tzinfo=UTC)
    started_at = finished_at - timedelta(
        seconds=sum(run.step_seconds.values()) + _RUN_OVERHEAD_SECONDS
    )
    run_id = str(uuid7())
    offers = [demo.offer(run_id, started_at) for demo in run.offers]
    excluded = sum(sum(reasons.values()) for reasons in run.stopped_by_step.values())
    collected = sum(run.items_by_source.values())
    qualified_by_source: dict[str, int] = {}
    for offer in offers:
        for source in offer.sources:
            qualified_by_source[source] = qualified_by_source.get(source, 0) + 1
    summary = RunSummary(
        run_id=run_id,
        profile_key=PROFILE_KEY,
        started_at=started_at,
        finished_at=finished_at,
        dry_run=False,
        items_by_source=run.items_by_source,
        qualified_by_source=qualified_by_source,
        search_keywords=DEMO_KEYWORDS,
        keywords_by_source=_keywords_by_source(run, offers),
        offers_by_status={OfferStatus.QUALIFIED: len(offers), OfferStatus.EXCLUDED: excluded},
        average_score=round(sum(_score(o) for o in offers) / len(offers), 1),
        merged_count=run.merged,
        # Every item collected is already seen, merged, or one of the new offers counted above.
        already_seen_count=collected - run.merged - len(offers) - excluded,
        stopped_by_step={step: dict(reasons) for step, reasons in run.stopped_by_step.items()},
        failed_sources=[],
        cost_by_step=run.cost_by_step,
        total_cost_usd=round(sum(run.cost_by_step.values()), 4),
        triage_learning=TriageLearning(outcome="too_few", decisions=0, patterns=0)
        if run.days_ago == 2
        else TriageLearning(outcome="learned", decisions=5, patterns=3),
        step_seconds=run.step_seconds,
    )
    return WrittenRun(summary=summary, offers=offers)


def _score(offer: QualifiedOffer) -> int:
    assert offer.score is not None, "every demo offer is scored"
    return offer.score.score


def _keywords_by_source(
    run: DemoRun, offers: list[QualifiedOffer]
) -> dict[str, dict[str, KeywordYield]]:
    """What each keyword found and qualified on each source: the items a source collected spread
    over the keywords, and the run's offers counted for the keywords that found them."""
    yields: dict[str, dict[str, KeywordYield]] = {}
    for source, items in run.items_by_source.items():
        per_keyword = {}
        for index, keyword in enumerate(DEMO_KEYWORDS):
            # An uneven but fixed spread: the first keywords, broader, find more.
            found = max(1, items * (len(DEMO_KEYWORDS) - index) // 45)
            qualified = sum(
                1 for o in offers if source in o.sources and keyword in o.candidate.keywords
            )
            per_keyword[keyword] = KeywordYield(found=found, qualified=qualified)
        yields[source] = per_keyword
    return yields


@dataclass(frozen=True)
class DemoDecision:
    """A decision the demo's user already took on an offer, found by its source's id."""

    native_id: str
    status: TrackingStatus
    note: str | None = None
    reason: DismissalReason | None = None


# The triage of the older offers, so every tab of the inbox holds something; the latest run's
# offers are left new, as a morning's would be.
DEMO_DECISIONS = (
    DemoDecision(
        "co-7731",
        "applied",
        note="Proposal sent; a call with their CTO is planned for Thursday.",
    ),
    DemoDecision("fw-20481", "interested", note="Ask whether pgvector is already in production."),
    DemoDecision("wttj-halvarde-assistant", "interested"),
    DemoDecision("li-4103398", "dismissed", reason="rate"),
    DemoDecision("fm-2841107", "dismissed", reason="stack"),
    DemoDecision("fw-20977", "interested"),
)
# Offers the demo's user opened without deciding yet.
DEMO_OPENED = ("cd-519284", "up-021789", "hm-astrelle-ai-contract")


@dataclass(frozen=True)
class DemoDraft:
    """The draft of an application the demo's user had the AI write, found by its offer's source's
    id: a demo has no model key, so a visitor sees the feature on it."""

    native_id: str
    text: str
    gaps: list[str]
    answers: list[DraftAnswer] = field(default_factory=list)


# The draft of the application already sent, and of one the user is about to send with the
# answers to its site's questions, drawn from the example profile against the offer.
DEMO_DRAFTS = (
    DemoDraft(
        "co-7731",
        "Hello,\n\n"
        "Reading 8,000 support emails a week, checking each shipment and routing the hard cases "
        "to a person is the kind of agent I build. I recently built **a support triage agent "
        "that handles 10,000 tickets a month**, from reading the request to the answer drafted "
        "for the team.\n\n"
        "What I would bring to your project:\n\n"
        "- the agent built end to end in Python with LangGraph;\n"
        "- its tool calls to your internal APIs;\n"
        "- a rollout to production, not a demo.\n\n"
        "Could we have a short call this week, so you can tell me about your ticket volumes and "
        "the cases you want a human to keep?\n\n"
        "Best regards,\n"
        "Alex Martin",
        ["The offer asks for evaluation on past tickets, which your profile does not detail."],
    ),
    DemoDraft(
        "fw-20481",
        "Bonjour,\n\n"
        "Un assistant qui répond aux gestionnaires à partir des conditions générales et des "
        "avenants, c'est le type de système que je construis. J'ai conçu **une plateforme RAG "
        "documentaire pour une scale-up de la legal-tech**, de l'indexation à la recherche.\n\n"
        "Ce que j'apporterais à votre projet :\n\n"
        "- la chaîne d'indexation et la recherche hybride en Python ;\n"
        "- PostgreSQL, sur lequel j'ai bâti trois ans de pipelines de données ;\n"
        "- une mise en production, pas une démo.\n\n"
        "Pourrions-nous échanger cette semaine sur vos contrats et sur ce que l'équipe data a "
        "déjà en place ?\n\n"
        "Bien cordialement,\n"
        "Alex Martin",
        ["The offer asks for LangChain and pgvector, which your profile does not state."],
        [
            DraftAnswer(question=q.text, choices=q.choices, answer=answer)
            for q, answer in zip(
                _FW_20481_QUESTIONS,
                [
                    "Oui",
                    "J'ai conçu une plateforme RAG documentaire pour une scale-up de la "
                    "legal-tech, en freelance. Je construis ces systèmes jusqu'à leur mise en "
                    "production, en Python.",
                    "",  # a rate: the user's to answer
                ],
                strict=True,
            )
        ],
    ),
)


@dataclass(frozen=True)
class DemoCv:
    """A CV the demo's user had the AI tailor to an offer, found by its offer's source's id."""

    native_id: str
    content: CvContent


# The CV sent with that application, drawn from the example profile against the offer.
DEMO_CVS = (
    DemoCv(
        "co-7731",
        CvContent(
            headline="AI engineer · support automation agents",
            summary="Freelance AI engineer who builds LLM agents and retrieval systems that run in "
            "production. Built a support triage agent handling 10k tickets per month, from the "
            "request to the drafted answer.",
            positions=[
                CvPosition(
                    role="Freelance AI engineer",
                    company="Self-employed",
                    location="Lyon, France",
                    dates="Jan 2023 – Present",
                    highlights=[
                        "Built a support triage agent handling 10k tickets per month",
                        "Wrote MCP servers giving assistants access to internal tools",
                        "Designed a document RAG platform for a legal-tech scale-up",
                    ],
                ),
                CvPosition(
                    role="Backend engineer",
                    company="Northwind Analytics",
                    location="Lyon, France",
                    dates="2019 – 2022",
                    highlights=[
                        "Built Python APIs and data pipelines on FastAPI and PostgreSQL",
                    ],
                ),
                CvPosition(
                    role="Junior developer",
                    company="Contoso Software",
                    location="Lyon, France",
                    dates="2017 – 2019",
                ),
            ],
            skills=["Python", "LangGraph", "RAG", "MCP", "FastAPI", "PostgreSQL"],
            education=["MSc Computer Science, Example University, 2015 – 2017"],
            languages=["French", "English"],
        ),
    ),
)
