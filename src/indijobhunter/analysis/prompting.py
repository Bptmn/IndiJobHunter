r"""Prompt templates of the LLM steps, and the profile block they share.

Each step's prompt is a Markdown file in `prompts/`: a system part, the `---HUMAN---` marker,
then a human part with `{placeholders}`. It becomes a LangChain `ChatPromptTemplate` (system
then human message), built once per file. Values are inserted as data: a value containing the
marker or braces cannot change the template. Nor can it end the tag the prompt wraps it in
(`<offer>`, `<facts>`...): an offer's text holding `</offer>` would otherwise close its block
early and write what follows as if it were the prompt's own, so a closing tag of one of the
prompt's tags inside a value is written `<\/offer>`, which the model still reads as text. A model
reads the tag through the disguises Unicode allows, so the escaping does too: a value loses its
invisible format characters (a zero-width space or a soft hyphen inside the tag), and a tag is
found in the compatibility form of its characters (fullwidth brackets and letters, mathematical
letters).

What every call of a step shares, the instructions and the profile, comes first, in the system
part, and the offer last, in the human part: the providers that cache on their own reuse the
longest prefix a run's calls share (OpenAI from 1,024 tokens, DeepSeek in blocks of 64), so a
run's calls of one step pay that prefix at a fraction of its price. Anthropic's models would
cache only with a `cache_control` mark, which the app does not send. Third-party text stays out
of the system part, which models weigh the most: the score's triage summary, drawn in part from
offers, heads its human part, still shared by every score call of a run.
"""

import re
import unicodedata
from functools import cache
from importlib import resources
from typing import Any

import yaml
from langchain_core.messages import BaseMessage
from langchain_core.prompts import ChatPromptTemplate

from indijobhunter.config.profile import Profile

HUMAN_MARKER = "---HUMAN---"


@cache
def prompt_source(name: str) -> str:
    """Raw text of `prompts/{name}.md`."""
    return (
        resources.files("indijobhunter.analysis")
        .joinpath("prompts", f"{name}.md")
        .read_text("utf-8")
    )


@cache
def prompt_template(name: str) -> ChatPromptTemplate:
    """The chat template of `prompts/{name}.md`: its system part, then its human part."""
    system, _, human = prompt_source(name).partition(HUMAN_MARKER)
    return ChatPromptTemplate.from_messages([("system", system.strip()), ("human", human.strip())])


@cache
def _closing_tags_of(name: str) -> re.Pattern[str] | None:
    """A closing tag of one of the tags `prompts/{name}.md` wraps its values in, as a value could
    write it (any case, spaces inside); None for a prompt without tags."""
    tags = sorted(set(re.findall(r"</([a-z_]+)>", prompt_source(name))))
    if not tags:
        return None
    return re.compile(rf"<\s*/\s*({'|'.join(tags)})\b", re.IGNORECASE)


def _without_format_characters(value: str) -> str:
    """`value` without its invisible format characters (Unicode category Cf: zero-width spaces
    and joiners, soft hyphens, direction marks, tag characters): an analysis reads nothing in
    them, and one placed inside a closing tag would hide it from the escaping, not from a model."""
    return "".join(char for char in value if unicodedata.category(char) != "Cf")


def _compatibility_form(value: str) -> str:
    """`value` with each character that has a one-character compatibility form (NFKC) replaced by
    it: a fullwidth less-than sign (U+FF1C) reads `<`, a fullwidth or mathematical letter its
    letter. The same length, so a match in it maps back to `value`."""
    return "".join(
        form if len(form := unicodedata.normalize("NFKC", char)) == 1 else char for char in value
    )


def _escape_closing_tags(name: str, value: str) -> str:
    r"""`value` with every closing tag of prompt `name`'s tags escaped, in whatever compatibility
    form of its characters (`</offer>` becomes `<\/offer>`), so it stays inside the tag it is
    inserted in."""
    closing_tags = _closing_tags_of(name)
    if closing_tags is None:
        return value
    escaped: list[str] = []
    end = 0
    for tag in closing_tags.finditer(_compatibility_form(value)):
        escaped += [value[end : tag.start()], f"<\\/{tag.group(1)}"]
        end = tag.end()
    return "".join([*escaped, value[end:]])


def build_messages(name: str, **values: str) -> list[BaseMessage]:
    """The messages of prompt `name` filled with `values`, each kept inside its tag; a missing
    value raises `KeyError`."""
    safe_values = {
        key: _escape_closing_tags(name, _without_format_characters(value))
        for key, value in values.items()
    }
    return prompt_template(name).format_messages(**safe_values)


def as_yaml(block: dict[str, Any]) -> str:
    """`block` as YAML for a prompt, in its order, with its accents."""
    return yaml.safe_dump(block, allow_unicode=True, sort_keys=False).strip()


def profile_block(profile: Profile) -> str:
    """The profile as the relevance filter, the score and the triage summary read it: identity,
    what it looks for and what it avoids.

    None of the eliminatory rules (contract types, work modes, countries, pay...): code decides
    on them, so no prompt rates an offer on them. No scoring criterion either: the score lists
    them apart, without their weights, which only the code applies.
    """
    identity = profile.identity.model_dump(mode="json")
    # A position's fields the user left empty (a company, a place, dates) are left out: relevance
    # reads the profile for every offer, so an empty field would cost tokens on each.
    identity["experiences"] = [
        experience.model_dump(mode="json", exclude_defaults=True)
        for experience in profile.identity.experiences
    ]
    return as_yaml(
        {"identity": identity, "looking_for": profile.looking_for, "avoid": profile.avoid}
    )
