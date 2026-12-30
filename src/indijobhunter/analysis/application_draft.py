"""The draft of an application to one offer, written by the LLM from the profile against the
offer's own text, in one call: the message the user sends the client, in Markdown that the
interface's editor shows formatted (paragraphs, a little bold, a list where it lists or answers
several points), what the offer asks that the profile does not state (the gaps), for the user to
add themselves if it is true, and
an answer to each question the site's application form asks (`SourceFacts.application_questions`),
empty where the profile does not settle it. The user sends it all themselves: the app never
applies in their place (docs/decisions.md, "Applying: the app prepares, the user sends").

One caller, on the user's request only: the API's `POST /offers/{offer_id}/application-draft`,
which keeps the draft with the offer for the user to change (docs/api.md). A run never writes one.

The message's shape follows the offer: when its text asks the candidates questions or points to
cover in their message, the draft answers each in order, as a numbered list; otherwise it is a short
message. The draft draws only on what the profile and the user's note state: the prompt forbids
inventing an experience, a figure or a skill, and lists instead what the offer asks that neither
states; a question of the offer's they do not settle, a rate or an availability always, is left to
the user as a placeholder in brackets. Its only links are the profile's own (`cv.links`) or the
note's, never one from the offer. When the offer asks its candidates to put a given word or
short phrase in their message to show they read it, the model copies it apart from the draft and
the code puts it alone on the message's first line, once it finds it in the offer's text: the one
instruction of the offer's the draft follows, held to a few words of plain text. The offer's
text, its facts and the score's explanations (written by a model that read the offer) are
untrusted, kept in the human part of the prompt. The language is the offer's own, as the
extraction read it, decided here rather than by the model.
"""

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.extract import MAX_ANALYSED_TEXT_CHARS
from indijobhunter.analysis.prompting import as_yaml, build_messages
from indijobhunter.config.profile import Profile
from indijobhunter.domain.items import ApplicationQuestion
from indijobhunter.domain.output import QualifiedOffer
from indijobhunter.domain.results import StepCost
from indijobhunter.llm.client import LLMClient

STEP = "application_draft"
# The longest draft kept, generated or changed by the user: the prompt asks for 450 words at most
# when the offer asks the candidates questions, some 3,000 characters, so the cap leaves the user
# room to write more of their own.
MAX_DRAFT_CHARS = 5000
# What the user may tell the model for one draft: a few sentences, not a draft of their own.
MAX_DRAFT_NOTE_CHARS = 500
# The gaps kept, each one short sentence: a longer list would read as a second letter. The line
# naming the proof of reading, when the draft carries one, comes before them.
MAX_DRAFT_GAPS = 5
MAX_GAP_CHARS = 300
# Each criterion's explanation, as the score wrote it: a sentence; the cap bounds what a long one
# adds to the prompt.
MAX_EXPLANATION_CHARS = 400
# An answer to one question of the site's form: a choice, or a few sentences of free text.
MAX_ANSWER_CHARS = 1200
# The proof of reading an offer may ask: a word or a short phrase, never a link, an address or a
# currency, which an offer's text could slip in under the user's name.
MAX_PROOF_WORDS = 12
MAX_PROOF_CHARS = 120
PROOF_REFUSED = re.compile(r"://|www\.|@|[$€£¥%]")
PROOF_QUOTES = "\"' "
# Typographic quotes and apostrophes read as plain ones, and a Markdown escape as the character it
# escapes, so a phrase the model copied plainly is found in a text that writes them otherwise.
PLAIN_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "«": '"', "»": '"'})
MARKDOWN_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|~<>])")
# Where a sentence that opens on the phrase stops: its end, with the bold or the quote that
# closes it, or the end of its line. A greeting line before it ("Hello,", "Hi Sam,") and a list's
# first item, which is not a sentence of the opening.
SENTENCE_END = re.compile(r"[.!?][\"'”’*_)]*(?=\s|$)|\n")
GREETING_LINE = re.compile(r"[^\n.!?]{1,40}[,!:][ \t]*\n+")
LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s")
PROOF_NOT_CARRIED = (
    "The offer asks its candidates to write a word or phrase to show they read it, which the "
    "draft does not carry: check the offer and add it yourself if it is right."
)
# An ISO 639-1 code, the shape the extraction is asked for.
LANGUAGE_CODE = re.compile(r"[a-z]{2}")


class ApplicationDraftOutput(BaseModel):
    """The draft of one application, and what the offer asks that the person does not state."""

    # First, so the model copies the phrase before it writes the message. It also writes it alone
    # on the draft's first line, as the offer asks, which the code checks and spells as the offer.
    proof_of_reading: str = Field(
        default="",
        description="The word or short phrase the offer's text asks the candidates to write in "
        "their message to show they read it, copied exactly as the text writes it, without its "
        "quotes; empty when it asks none, or when the rule leaves it out, named in `gaps` instead.",
    )
    draft: str = Field(
        max_length=MAX_DRAFT_CHARS,
        description="The message to the client in Markdown, signed with the person's name, in the "
        "language the user message gives: when the offer's text asks the candidates questions or "
        "points to cover, a short opening, a numbered answer to each in the order asked and a "
        "line proposing the next step, 450 words at most; otherwise about 120 to 200 words in "
        "short paragraphs; when `proof_of_reading` is not empty, that phrase alone on the first "
        "line, a paragraph of its own, and never again in the message.",
    )
    gaps: list[str] = Field(
        description="What the offer asks for that neither the profile nor the note states, each "
        "placeholder of the draft included and listed first, at most five, each one short "
        'sentence in English addressing the person as "you", none of them a question of the '
        "<questions> block; empty when there is none."
    )
    answers: list[str] = Field(
        default_factory=list,
        description="One answer per question of the <questions> block, in its order, in the "
        "offer's language: one of the choices given, written as given, or a few sentences for a "
        "question without choices; an empty string where the profile and the note do not settle "
        "it. Empty when the block holds no question.",
    )


class DraftAnswer(BaseModel):
    """A question of the site's application form and the draft's answer to it, empty where the
    person answers it themselves."""

    question: str
    choices: list[str] = Field(default_factory=list)
    answer: str = Field(max_length=MAX_ANSWER_CHARS)


@dataclass(frozen=True)
class WrittenDraft:
    """The draft as the model wrote it, its gaps cleaned, its answers matched to the questions,
    and what the call cost."""

    text: str
    gaps: list[str]
    answers: list[DraftAnswer]
    cost: StepCost


def clean_gaps(raw: list[str]) -> list[str]:
    """Strip, drop empty and over-long items, dedupe case-insensitively, then cap the list."""
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw:
        gap = item.strip()
        if not gap or len(gap) > MAX_GAP_CHARS or gap.casefold() in seen:
            continue
        seen.add(gap.casefold())
        kept.append(gap)
    return kept[:MAX_DRAFT_GAPS]


def _plain(text: str) -> str:
    """The text with plain quotes, no Markdown escape and single spaces, as phrases are compared."""
    return " ".join(MARKDOWN_ESCAPE.sub(r"\1", text.translate(PLAIN_QUOTES)).split())


def proof_of_reading(raw: str, offer_text: str) -> str:
    """The proof of reading the model copied, as the offer's text writes it (its case first), on
    one line, or empty: when it is too long, holds a link, an address or a currency, or is not a
    whole phrase of the text the model read, which keeps it from writing anything of its own on
    the message's first line."""
    phrase = _plain(raw).strip(PROOF_QUOTES)
    if (
        not phrase
        or len(phrase) > MAX_PROOF_CHARS
        or len(phrase.split()) > MAX_PROOF_WORDS
        or PROOF_REFUSED.search(phrase)
    ):
        return ""
    # A whole phrase, never one inside a word ("ai" in "details"), in the text's own case when
    # it writes it so, else in whatever case it writes it.
    text = _plain(offer_text)
    pattern = rf"(?<!\w){re.escape(phrase)}(?!\w)"
    found = re.search(pattern, text) or re.search(pattern, text, re.IGNORECASE)
    return found.group(0) if found else ""


def with_proof_of_reading(
    draft: str, gaps: list[str], copied: str, proof: str
) -> tuple[str, list[str]]:
    """The draft with the proof of reading alone on its first line, a paragraph of its own before
    the message, and a line first in the gaps naming it, so the user keeps it. The model writes
    the phrase it `copied` alone on the first line, as the prompt asks: that line gives way to the
    code's, so the phrase is not there twice, and goes when the code did not keep the phrase, which
    the gaps then name for the user to check. A first sentence that opens on the phrase goes too;
    an empty message stays empty."""
    if copied.strip():
        draft = _without_the_phrase_s_line(draft, copied)
    if not proof:
        return draft, [PROOF_NOT_CARRIED, *gaps] if copied.strip() else gaps
    draft = _without_a_sentence_on_the_phrase(_without_the_phrase_s_line(draft, proof), proof)
    if not draft:
        return "", gaps
    named = f'The draft starts with "{proof}", as the offer asks its candidates: keep it.'
    return f"{proof}\n\n{draft}", [named, *gaps]


def _without_the_phrase_s_line(draft: str, phrase: str) -> str:
    """The draft without its first line when that line holds the phrase alone."""
    first_line, _, rest = draft.partition("\n")
    alone = _plain(first_line).strip(PROOF_QUOTES + ".,:;!*").casefold()
    if alone == _plain(phrase).strip(PROOF_QUOTES).casefold():
        return rest.strip()
    return draft


def _without_a_sentence_on_the_phrase(message: str, proof: str) -> str:
    """The message without its first sentence, after a greeting line if any, when that sentence
    opens on the phrase: Haiku, asked to write the phrase alone above the message, still opened
    the message on it in five trials of six ("Clarity matters to me..."), which reads as a trick
    to pass the check. Only a sentence that starts with the phrase goes, so a common word ("me")
    the message uses elsewhere stays, and never a list's first item."""
    greeting = GREETING_LINE.match(message)
    head, body = (
        (message[: greeting.end()], message[greeting.end() :]) if greeting else ("", message)
    )
    opens_on_it = re.compile(rf"[\W_]*{re.escape(proof)}(?!\w)", re.IGNORECASE)
    if LIST_ITEM.match(body) or not opens_on_it.match(_plain(body)):
        return message
    sentence_end = SENTENCE_END.search(body)
    remainder = body[sentence_end.end() :].lstrip() if sentence_end else ""
    return (head + remainder).strip()


def matched_answers(questions: list[ApplicationQuestion], raw: list[str]) -> list[DraftAnswer]:
    """Each question with the answer given in its place, empty when there is none, it is too long
    or, for a question with choices, it names none of them (the choice's own spelling kept). When
    the model gave more or fewer answers than questions, which one answers which is unsure: only
    those that name a choice of their question are kept, a written one could sit under another."""
    counted = len(raw) == len(questions)
    answers: list[DraftAnswer] = []
    for position, question in enumerate(questions):
        answer = raw[position].strip() if position < len(raw) else ""
        if question.choices:
            chosen = {choice.casefold(): choice for choice in question.choices}
            answer = chosen.get(answer.casefold(), "")
        elif not counted:
            answer = ""
        if len(answer) > MAX_ANSWER_CHARS:
            answer = ""
        answers.append(DraftAnswer(question=question.text, choices=question.choices, answer=answer))
    return answers


def _questions_view(questions: list[ApplicationQuestion]) -> str:
    """The form's questions, numbered, each on one line with its choices quoted, for the prompt;
    empty when none. A line break or a quote in the site's text cannot pass for another question
    or another choice."""
    lines = []
    for number, question in enumerate(questions, start=1):
        quoted = ", ".join(f'"{_one_line(choice)}"' for choice in question.choices)
        choices = f" (choices: {quoted})" if quoted else ""
        lines.append(f"{number}. {_one_line(question.text)}{choices}")
    return "\n".join(lines)


def _one_line(text: str) -> str:
    """The text on one line, its quotes made single, as the prompt lists it."""
    return " ".join(text.split()).replace('"', "'")


def _profile_view(profile: Profile) -> dict[str, Any]:
    """What the draft may say of the person: their identity (the name signs it), what they look
    for, and the links of their CV (a portfolio, a repository), shown where an offer asks for
    examples of their work. Not what they avoid, which has no place in a message to a client, nor
    the eliminatory criteria: a rate or a work mode in the first message is theirs to bring up; nor
    their email and phone, which the site already carries."""
    data = profile.model_dump(mode="json")
    return {
        "identity": data["identity"],
        "looking_for": data["looking_for"],
        "links": data["cv"]["links"],
    }


def facts_view(offer: QualifiedOffer) -> dict[str, Any]:
    """The facts read from the offer that tell the client's need: who, where, how long, with
    what. Not its pay, which the draft never states."""
    extracted = offer.extracted
    facts = offer.candidate.facts
    return {
        "client": (extracted.client if extracted else None) or facts.company,
        "location": (extracted.location_text if extracted else None) or facts.locality,
        "work_mode": extracted.work_mode.remote_policy.value if extracted else None,
        "duration": extracted.duration_text if extracted else None,
        "stack": extracted.stack if extracted else facts.skills,
    }


def assessment_view(offer: QualifiedOffer) -> dict[str, Any]:
    """How the offer fits the person, as the run's relevance and score told it."""
    score = offer.score
    return {
        "relevance": offer.relevance.reason if offer.relevance else None,
        "fit": score.justification if score else None,
        "criteria": [criterion.explanation[:MAX_EXPLANATION_CHARS] for criterion in score.criteria]
        if score
        else [],
    }


def _language_of(offer: QualifiedOffer) -> str:
    """The language to write in: the offer's own, as the extraction read it."""
    code = offer.extracted.language if offer.extracted else None
    # The code comes from the offer's text through the extraction, and this line stands outside the
    # tags of untrusted data: only a code's shape reaches it.
    if code and LANGUAGE_CODE.fullmatch(code):
        return f'the language whose ISO 639-1 code is "{code}"'
    return "the language the offer is written in"


def write_application_draft(
    profile: Profile,
    offer: QualifiedOffer,
    note: str,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> WrittenDraft:
    """Ask the model for the draft of an application to `offer` from `profile`, following the
    user's `note` for this draft (empty: none), with an answer to each question of the site's
    application form."""
    questions = offer.candidate.facts.application_questions
    # As far as the extraction and the score read it: the prompt's size stays bounded.
    text = offer.candidate.text[:MAX_ANALYSED_TEXT_CHARS]
    messages = build_messages(
        STEP,
        profile=as_yaml(_profile_view(profile)),
        title=offer.candidate.title or offer.title,
        text=text,
        facts=as_yaml(facts_view(offer)),
        assessment=as_yaml(assessment_view(offer)),
        questions=_questions_view(questions),
        note=note.strip(),
        language=_language_of(offer),
    )
    result = llm.invoke_structured(STEP, ApplicationDraftOutput, messages, metadata)
    output = result.parsed
    proof = proof_of_reading(output.proof_of_reading, text)
    draft, gaps = with_proof_of_reading(
        output.draft.strip(), clean_gaps(output.gaps), output.proof_of_reading, proof
    )
    return WrittenDraft(
        text=draft,
        gaps=gaps,
        answers=matched_answers(questions, output.answers),
        cost=result.cost,
    )
