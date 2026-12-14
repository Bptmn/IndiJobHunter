"""The documentation's three levels stay in step: the architecture diagram, the guide and the
pages of `docs/` (`.claude/rules/docs.md`).

One zone of the diagram is one section of the guide and one file of `docs/`, under the same
name; every page is linked from the guide; no internal link or anchor is broken, in the agents'
pages too, nor any heading a file names in prose; the commands quoted exist; the run graph's
nodes are named as the code names them; `.claude/` versions only the agents' shared files; and
the project's site shows the graph's steps and the sources as the README does, its files built
and its links into the repository whole.
"""

import base64
import json
import os
import re
import subprocess
import zlib
from collections import Counter
from pathlib import Path

from indijobhunter.cli import app
from indijobhunter.graph.build import OFFER_NODE, build_offer_graph, build_run_graph
from indijobhunter.sources import SOURCE_REGISTRY

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
SECURITY = ROOT / "SECURITY.md"  # how to report a vulnerability
CONTRIBUTING = ROOT / "CONTRIBUTING.md"  # how to contribute, with an agent or without
AGENTS = ROOT / "AGENTS.md"  # the guide every agent follows
CLAUDE = ROOT / "CLAUDE.md"  # imports AGENTS.md for Claude Code
DOCS = ROOT / "docs"
GUIDE = DOCS / "README.md"  # the page a person reads, which GitHub shows with the folder
DIAGRAM = DOCS / "architecture.excalidraw"
DIAGRAM_IMAGE = DOCS / "architecture.svg"  # its export, linked from the README
SITE_PAGE = ROOT / "site" / "index.html"  # the project's site, on GitHub Pages
SITE_REPOSITORY = "https://github.com/Bptmn/IndiJobHunter"  # where its links point
SITE_DEMO = "https://demo.indijobhunter.bvelabs.dev/"  # the demo its buttons open beside GitHub
GUIDE_MAX_WORDS = 12500
README_MAX_WORDS = 1100  # short, as well-known projects' READMEs are, with its author's section
# A heading named in prose, as comments, docstrings and the agents' rules do: `docs/api.md`,
# "Restarts". Line breaks are joined first, with the comment marker that opens the next line.
HEADING_NAMED_IN_PROSE = re.compile(r'(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.md)`?,\s+"([^"]+)"')
LINE_BREAK = re.compile(r"\n\s*(?:#+|//|\*|--)?\s*")
# What the diagram draws of an element. Excalidraw's export migrates the rest of an element's
# fields (its version, its index, how arrows are bound), which says nothing of what is shown.
DRAWN = (
    "type",
    "x",
    "y",
    "width",
    "height",
    "angle",
    "strokeColor",
    "backgroundColor",
    "fillStyle",
    "strokeWidth",
    "strokeStyle",
    "roughness",
    "opacity",
    "roundness",
    "points",
    "text",
    "fontSize",
    "fontFamily",
    "textAlign",
    "verticalAlign",
    "containerId",
    "startArrowhead",
    "endArrowhead",
    "link",
)

EXPECTED_COMMANDS = {
    "validate",
    "run",
    "keywords",
    "collect-sample",
    "benchmark-models",
    "api",
    "openapi",
}


def _without_code_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.DOTALL | re.MULTILINE)


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading: lowercase, punctuation dropped, spaces to dashes."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _anchors(page: Path) -> set[str]:
    anchors: set[str] = set()
    text = _without_code_blocks(page.read_text("utf-8"))
    for heading in re.findall(r"^#{1,6} (.+)$", text, re.M):
        slug, n = _slug(heading), 1
        while slug in anchors:
            slug, n = f"{_slug(heading)}-{n}", n + 1
        anchors.add(slug)
    return anchors


def _pages() -> list[Path]:
    return sorted(DOCS.rglob("*.md"))


def _repository_files() -> list[Path]:
    """The repository's files, committed or new, as Git lists them: what it ignores is left out
    (the sessions' worktrees, one contributor's own agent setup, `node_modules`, `.env`)."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [ROOT / name for name in listed.split("\0") if name and (ROOT / name).is_file()]


def _agents_pages() -> list[Path]:
    """The agents' rules and skills (`.claude/`)."""
    return sorted(
        file
        for file in _repository_files()
        if file.suffix == ".md" and file.relative_to(ROOT).parts[0] == ".claude"
    )


def _documentation() -> dict[Path, str]:
    pages = [README, SECURITY, CONTRIBUTING, AGENTS, CLAUDE, *_pages(), *_agents_pages()]
    return {page: page.read_text(encoding="utf-8") for page in pages}


def _links(text: str) -> list[str]:
    return re.findall(r"\]\(([^)\s]+)\)", _without_code_blocks(text))


def _zones() -> dict[str, str]:
    """Each zone of the diagram, by the guide's anchor its link points to: its name, read in the
    diagram's texts."""
    elements = [e for e in json.loads(DIAGRAM.read_text("utf-8"))["elements"] if not e["isDeleted"]]
    first_lines = {e["text"].split("\n")[0] for e in elements if e["type"] == "text"}
    zones = {}
    for element in elements:
        link = element.get("link") or ""
        if "docs/README.md#" in link:
            zones[link.split("#", 1)[1]] = element["id"]
    headings = {
        _slug(h): h
        for h in re.findall(r"^## (.+)$", _without_code_blocks(GUIDE.read_text("utf-8")), re.M)
    }
    named = {}
    for anchor in zones:
        assert anchor in headings, f"the diagram links to a missing section of the guide: #{anchor}"
        name = headings[anchor]
        assert name in first_lines, f"no zone of the diagram is named {name!r}"
        named[anchor] = headings[anchor]
    return named


def _drawn(elements: list[dict]) -> list[tuple[str, dict]]:
    """The live elements of a scene, in the order they are drawn (the array's order is the
    z-order), each reduced to what the diagram draws of it."""
    return [
        (e["id"], {key: e.get(key) for key in DRAWN}) for e in elements if not e.get("isDeleted")
    ]


def _scene_embedded_in(svg: str) -> dict:
    """The scene Excalidraw embeds in an SVG it exports ("embed scene"): a JSON wrapper, in base64
    as a byte string, whose `encoded` field is the scene's JSON, deflated, as a byte string too."""
    payload = re.search(r"<!-- payload-start -->(.*?)<!-- payload-end -->", svg, flags=re.DOTALL)
    assert payload, "docs/architecture.svg holds no scene: export it with 'Embed scene' on"
    wrapper = json.loads(base64.b64decode(payload.group(1)).decode("latin-1"))
    encoded = wrapper["encoded"].encode("latin-1")
    return json.loads(zlib.decompress(encoded) if wrapper["compressed"] else encoded)


def _registered_command_names() -> set[str]:
    """Typer names a command by `name=` or, failing that, by its function name with dashes."""
    names = set()
    for command in app.registered_commands:
        assert command.callback is not None
        names.add(command.name or command.callback.__name__.replace("_", "-"))
    return names


def _quoted_commands(text: str) -> list[str]:
    commands = []
    for block in re.findall(r"```bash\n(.*?)```", text, flags=re.DOTALL):
        for line in block.splitlines():
            match = re.match(r"\s*uv run indijobhunter\s+([a-z][\w-]*)", line)
            if match:
                commands.append(match.group(1))
    return commands


def _graph_nodes() -> list[str]:
    """The run graph's nodes in order, the steps of an offer's way after `analyse_offer`."""
    nodes: list[str] = []
    for node in build_run_graph().nodes:
        if node.startswith("__"):
            continue
        nodes.append(node)
        if node == OFFER_NODE:
            nodes += [step for step in build_offer_graph().nodes if not step.startswith("__")]
    return nodes


def test_every_zone_of_the_diagram_has_its_section_in_the_guide_and_its_page() -> None:
    zones = _zones()
    assert len(zones) >= 11, "every zone of the diagram links to its section of the guide"
    assert not [anchor for anchor in zones if not (DOCS / f"{anchor}.md").exists()]


def test_the_readme_links_the_diagram_as_an_image_that_is_in_step_with_the_file() -> None:
    assert "](docs/architecture.svg)" in README.read_text("utf-8")
    shown = _drawn(_scene_embedded_in(DIAGRAM_IMAGE.read_text("utf-8"))["elements"])
    current = _drawn(json.loads(DIAGRAM.read_text("utf-8"))["elements"])
    assert shown == current, (
        "docs/architecture.svg is out of step with docs/architecture.excalidraw: "
        "export it again (.claude/rules/diagram.md)"
    )


def test_the_guide_links_every_page_of_the_docs() -> None:
    targets = _links(GUIDE.read_text("utf-8"))
    linked = {(GUIDE.parent / target.split("#")[0]).resolve() for target in targets}
    pages = [page for page in _pages() if page != GUIDE]
    assert not [str(page.relative_to(ROOT)) for page in pages if page.resolve() not in linked]


def test_the_guides_contents_link_every_section() -> None:
    """The contents at the guide's top list every section, so a section added is listed too; the
    anchors themselves are checked with every internal link."""
    text = _without_code_blocks(GUIDE.read_text("utf-8"))
    contents = re.search(r"^## Contents\n(.*?)^## ", text, re.M | re.S)
    assert contents is not None, "the guide opens on its contents"
    linked = set(re.findall(r"\]\(#([\w-]+)\)", contents.group(1)))
    sections = {_slug(heading) for heading in re.findall(r"^## (.+)$", text, re.M)} - {"contents"}
    assert sorted(sections - linked) == []


def test_the_guide_stays_short() -> None:
    words = len(GUIDE.read_text("utf-8").split())
    assert words <= GUIDE_MAX_WORDS, f"the guide has {words} words"


def test_the_readme_stays_short() -> None:
    """Its words, not its HTML tags, the tables' pipes nor the emoji of its headings and features,
    nor the sources' table, which grows by a row with each source."""
    sources_table = re.compile(r"^## \S+ Current sources\n.*?(?=^## )", re.M | re.S)
    readme = sources_table.sub("", README.read_text("utf-8"))
    text = re.sub(r"<[^>]+>", " ", readme)
    words = len([word for word in text.split() if re.search(r"\w", word)])
    assert words <= README_MAX_WORDS, f"the README has {words} words"


def test_the_readme_headings_anchor_on_github_as_ours() -> None:
    """A heading's emoji never carries a variation selector (U+FE0F) or a zero-width joiner
    (U+200D), which GitHub keeps in the anchor where `_slug` drops them, so a link the tests
    accept would lead nowhere on GitHub."""
    headings = re.findall(r"^## (.+)$", _without_code_blocks(README.read_text("utf-8")), re.M)
    assert headings
    for heading in headings:
        assert "\ufe0f" not in heading and "\u200d" not in heading, heading


def test_internal_links_and_anchors_resolve() -> None:
    broken = []
    for page, text in _documentation().items():
        for target in _links(text):
            if re.match(r"[a-z]+:", target):
                continue
            path, _, anchor = target.partition("#")
            file = (page.parent / path) if path else page
            if not file.exists():
                broken.append(f"{page.relative_to(ROOT)} -> {target}")
            elif anchor and file.suffix == ".md" and anchor not in _anchors(file):
                broken.append(f"{page.relative_to(ROOT)} -> {target} (no such heading)")
    assert not broken


def test_the_headings_named_in_prose_exist() -> None:
    """A page is named by its path from the root, or by its file name alone when it is unique
    (`diagram.md`)."""
    pages = list(_documentation())
    by_path = {page.relative_to(ROOT).as_posix(): page for page in pages}
    names = Counter(page.name for page in pages)
    # A name two pages share (`sources.md` in docs/ and .claude/rules/) needs its path.
    by_name = {page.name: page for page in pages if names[page.name] == 1}
    anchors = {page: _anchors(page) for page in pages}
    broken = []
    for file in _repository_files():
        try:
            text = file.read_text("utf-8")
        except UnicodeDecodeError:
            continue  # an image
        if ".md" not in text:
            continue
        for name, heading in HEADING_NAMED_IN_PROSE.findall(LINE_BREAK.sub(" ", text)):
            page = by_path.get(name) or by_name.get(name)
            if page is None:
                broken.append(f"{file.relative_to(ROOT)} -> {name} (no such page)")
            elif _slug(heading) not in anchors[page]:
                broken.append(f'{file.relative_to(ROOT)} -> {name}, "{heading}" (no such heading)')
    assert not broken


# Git with none of the machine's own configuration: no global or system file, and no global
# ignore file, which Git reads from `~/.config/git/ignore` even when no configuration names it.
_GIT_ALONE = ["git", "-c", f"core.excludesFile={os.devnull}"]
_GIT_ALONE_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _ignored_by_git(path: str, repository: Path) -> bool:
    check = subprocess.run(
        [*_GIT_ALONE, "check-ignore", "--no-index", "-q", path],
        cwd=repository,
        env=_GIT_ALONE_ENV,
    )
    return check.returncode == 0


def test_git_versions_the_shared_agent_files_and_ignores_a_contributors_own(
    tmp_path: Path,
) -> None:
    """`.claude/` is an allow-list: its rules, the `add-source` skill and `launch.json` stay
    versioned, while local settings, worktrees and a contributor's own skills, subagents and hooks
    are ignored.

    The paths are checked in a throwaway repository holding only the project's `.gitignore`, by a
    Git that reads none of the machine's configuration: in a checkout where a contributor's setup
    links `.claude/hooks` elsewhere, Git refuses to answer for a path beyond a symbolic link, and
    that checkout's own `.git/info/exclude`, or a global ignore file, would answer for rules the
    project does not version."""
    tracked_but_ignored = subprocess.run(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert not tracked_but_ignored
    shared = [
        ".claude/rules/new-part.md",
        ".claude/skills/add-source/SKILL.md",
        ".claude/launch.json",
    ]
    own = [
        "CLAUDE.local.md",
        ".claude/settings.local.json",
        ".claude/settings.json",
        ".claude/worktrees/a-session/README.md",
        ".claude/skills/a-contributors-skill/SKILL.md",
        ".claude/agents/a-reviewer.md",
        ".claude/hooks/a-hook.sh",
    ]
    subprocess.run([*_GIT_ALONE, "init", "-q", str(tmp_path)], check=True, env=_GIT_ALONE_ENV)
    (tmp_path / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    assert not [path for path in shared if _ignored_by_git(path, tmp_path)]
    assert not [path for path in own if not _ignored_by_git(path, tmp_path)]


def test_the_files_the_agent_guides_name_exist() -> None:
    guides = AGENTS.read_text("utf-8") + CLAUDE.read_text("utf-8")
    named = set(re.findall(r"(?<![\w/])((?:docs|\.claude)/[\w./-]+\.(?:md|excalidraw))", guides))
    assert not sorted(path for path in named if not (ROOT / path).exists())


def test_the_documentation_quotes_only_real_commands_and_shows_them_all() -> None:
    registered = _registered_command_names()
    assert registered >= EXPECTED_COMMANDS
    quoted = {cmd for text in _documentation().values() for cmd in _quoted_commands(text)}
    assert not sorted(quoted - registered), "the documentation quotes commands that do not exist"
    assert not sorted(EXPECTED_COMMANDS - quoted), "commands never shown in the documentation"


def test_the_readme_lists_the_run_graphs_steps_in_order() -> None:
    """A run's flow is a list in the README, never an image: GitHub shows one too small to read."""
    readme = README.read_text("utf-8")
    section = re.search(r"^## \S+ How it works\n(.*?)^## ", readme, re.M | re.S)
    assert section is not None
    assert "```mermaid" not in readme and not re.search(r"!\[|<img|<picture", section.group(1))
    items = [line for line in section.group(1).splitlines() if re.match(r"\s*(?:\d+\.|-) ", line)]
    named = re.findall(r"`([a-z_]+)`", "\n".join(items))
    assert [node for node in named if node in _graph_nodes()] == _graph_nodes()


def test_the_readme_lists_every_source_with_its_logo() -> None:
    """The sources are named in the README's own table, so adding one changes that table alone."""
    readme = README.read_text("utf-8")
    section = re.search(r"^## \S+ Current sources\n(.*?)^## ", readme, re.M | re.S)
    assert section is not None
    rows = [line for line in section.group(1).splitlines() if line.startswith("| <img")]
    assert len(rows) == len(SOURCE_REGISTRY)
    for spec in SOURCE_REGISTRY.values():
        assert spec.logo is not None
        logo = f'<img src="{spec.logo.relative_to(ROOT).as_posix()}"'
        name = f"| {spec.display_name} |"
        assert any(row.startswith(f"| {logo}") and name in row for row in rows), spec.name


def test_the_readmes_images_exist() -> None:
    """GitHub shows a missing image as a broken one, which no Markdown link check sees."""
    sources = re.findall(r'<(?:img src|source srcset)="([^"]+)"', README.read_text("utf-8"))
    assert sources
    assert [source for source in sources if not (ROOT / source).is_file()] == []


def test_the_site_lists_the_run_graphs_steps_in_order() -> None:
    """The site's run is the README's: every step, in the graph's order (docs/codebase.md, "The
    project's site")."""
    named = re.findall(r'<code class="node">([a-z_]+)</code>', SITE_PAGE.read_text("utf-8"))
    assert [node for node in named if node in _graph_nodes()] == _graph_nodes()


def test_the_site_shows_every_source_with_its_logo() -> None:
    """Twice: the strip under the opening and the cards of the Sources section."""
    page = SITE_PAGE.read_text("utf-8")
    section = re.search(r'<section id="sources".*?</section>', page, re.S)
    assert section is not None
    cards = re.findall(r'<li class="card source">(.*?)</li>', section.group(0), re.S)
    chips = re.findall(r'<li class="source-chip">(.*?)</li>', page, re.S)
    for items, name_in in ((cards, "<h3>{}</h3>"), (chips, ">{}")):
        assert len(items) == len(SOURCE_REGISTRY)
        for spec in SOURCE_REGISTRY.values():
            assert spec.logo is not None
            logo, name = f'src="logos/{spec.logo.name}"', name_in.format(spec.display_name)
            assert any(logo in item and name in item for item in items), spec.name


def test_the_site_is_one_static_page_of_its_own_files() -> None:
    """No script, no inline style and nothing from another site, which its Content-Security-Policy
    would block without a word: only links leave it."""
    page, style = SITE_PAGE.read_text("utf-8"), (SITE_PAGE.parent / "style.css").read_text("utf-8")
    policy = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)"', page)
    assert policy is not None and "default-src 'none'" in policy.group(1)
    assert "<script" not in page and not re.search(r"\s(?:style|on[a-z]+)=", page)
    loaded = re.findall(r'<(?:img|source|link)\b[^>]*?\b(?:src|srcset|href)="([^"]+)"', page)
    loaded += re.findall(r'url\("?([^")]+)"?\)', style)
    assert loaded and [name for name in loaded if re.match(r"[a-z]+:|//", name)] == []
    assert "@import" not in style


def test_the_built_site_has_every_file_its_page_and_style_name(tmp_path: Path) -> None:
    """The build copies the images from where the README takes them: a file moved there would
    leave the site with a broken image, which no link check sees."""
    built = tmp_path / "_site"
    subprocess.run([ROOT / "scripts" / "build-site.sh", built], cwd=tmp_path, check=True)
    page, style = (
        (built / "index.html").read_text("utf-8"),
        (built / "style.css").read_text("utf-8"),
    )
    named = re.findall(r'\b(?:src|href|srcset)="([^"#]+)"', page)
    named += re.findall(r'url\("?([^")]+)"?\)', style)
    local = [name for name in named if not name.startswith("https://")]
    assert "demo.gif" in local and "logos/collective-on-dark.svg" in local
    assert [name for name in local if not (built / name).exists()] == []


def test_the_site_puts_the_demo_beside_each_github_button() -> None:
    """Each button to the repository shares its group with one to the demo: a visitor can try
    the app wherever they are offered its code."""
    page = SITE_PAGE.read_text("utf-8")
    buttons = re.findall(r'<a class="button[^"]*"[^>]*\bhref="([^"]+)"', page)
    assert buttons.count(SITE_REPOSITORY) == buttons.count(SITE_DEMO) == 3
    groups = re.findall(r'<div class="[a-z]+-actions">(.*?)</div>', page, re.DOTALL)
    assert len(groups) == 3
    for group in groups:
        assert re.findall(r'<a [^>]*\bhref="([^"]+)"', group) in (
            [SITE_REPOSITORY, SITE_DEMO],
            [SITE_DEMO, SITE_REPOSITORY],
        )


def test_the_sites_author_card_leaves_the_calls_to_action_first() -> None:
    """The card about the author follows the closing call to action, its buttons outlined and
    smaller, so the repository and the demo stay the page's calls; and the page shows no email
    address, which a static page without a script hands to the bots that collect them."""
    page = SITE_PAGE.read_text("utf-8")
    card = re.search(r'<section class="card author".*?</section>', page, re.DOTALL)
    assert card is not None and page.index('<section class="card closing"') < card.start()
    assert set(re.findall(r'<a class="([^"]+)"', card.group(0))) == {"button-outline"}
    assert "mailto:" not in page


def test_the_sites_links_to_github_and_the_demo_open_a_new_tab() -> None:
    """A visitor keeps the site open behind GitHub or the demo; `noopener` without `noreferrer`,
    so GitHub still counts the site among the repository's referrers."""
    links = re.findall(r"<a [^>]*>", SITE_PAGE.read_text("utf-8"))
    leaving = [link for link in links if 'href="https://' in link]
    assert (
        leaving and [link for link in leaving if 'target="_blank" rel="noopener"' not in link] == []
    )


def test_the_sites_links_into_the_repository_resolve() -> None:
    """The site links the repository's pages on GitHub, which no internal link check reads."""
    links = re.findall(
        rf'href="{re.escape(SITE_REPOSITORY)}/blob/main/([^"#]+)(?:#([^"]+))?"',
        SITE_PAGE.read_text("utf-8"),
    )
    assert links
    for path, anchor in links:
        assert (ROOT / path).is_file(), path
        assert not anchor or anchor in _anchors(ROOT / path), f"{path}#{anchor}"


def test_the_run_graph_page_and_the_guide_name_every_step() -> None:
    for page in (DOCS / "run-graph.md", GUIDE):
        text = page.read_text("utf-8")
        assert not [node for node in _graph_nodes() if f"`{node}`" not in text], page.name
