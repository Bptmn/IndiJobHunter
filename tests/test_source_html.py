"""How the sources turn a site's HTML into the offer's text (`sources/html.py`)."""

from indijobhunter.sources.html import html_to_markdown, html_to_text


def test_html_to_text_keeps_the_words_one_paragraph_per_line():
    html = "<p>Hello&nbsp;<a href='https://x.io/a'>A</a></p><p></p><p>World</p>"
    assert html_to_text(html) == "Hello A\nWorld"


def test_html_to_text_drops_scripts_and_reads_nothing_as_empty():
    assert html_to_text(None) == ""
    assert html_to_text("") == ""
    assert html_to_text("a<br>b<script>x()</script><ul><li>one</li><li>two</li></ul>") == (
        "a\nb\none\ntwo"
    )


def test_html_to_markdown_keeps_the_layout():
    html = (
        "<h2>Mission</h2><p>Build <strong>agents</strong> and <em>RAG</em>.<br>Start: ASAP</p>"
        "<p>&nbsp;</p><p></p><ul><li>Python</li><li>LangGraph</li></ul>"
    )
    assert html_to_markdown(html) == (
        "## Mission\n\nBuild **agents** and *RAG*.\nStart: ASAP\n\n- Python\n- LangGraph"
    )


def test_html_to_markdown_keeps_words_apart_and_text_as_text():
    assert html_to_markdown("<h2>Profil<br>recherché</h2>") == "## Profil recherché"
    # A line of dashes under text stays a line, not an underline making a heading.
    assert html_to_markdown("<p>Avantages<br>---</p>") == "Avantages\n\\---"
    assert html_to_markdown("<p>snake_case</p>") == "snake_case"


def test_html_to_markdown_drops_links_images_and_code():
    html = (
        "<p>Apply <a href='https://evil.example/x'>here</a><img src='https://t.example/p.gif'>"
        "</p><style>.css-1{display:none}</style><script>x()</script>"
    )
    assert html_to_markdown(html) == "Apply here"
    assert html_to_markdown(None) == ""
