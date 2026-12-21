// A one-page CV in one column, drawn from JSON data (reporting/cv_document.py): `sys.inputs.cv`
// holds the name, the contact and the CV's content, `sys.inputs.density` how tight it is set,
// from 1 (roomy) to 0 (tightest), which the code lowers until the CV holds one page. One column,
// standard headings and the contact in the text itself, so an applicant tracking system reads it
// in order.
#let cv = json(bytes(sys.inputs.cv))
#let d = float(sys.inputs.at("density", default: "1"))
#let accent = rgb("#2f7a5b")
#let muted = luma(85)

#set document(title: cv.name + " – CV", author: cv.name)
#set page(paper: "a4", margin: (x: 13mm + 5mm * d, y: 11mm + 5mm * d))
#set text(font: "Libertinus Serif", size: 9.6pt + 1.4pt * d, lang: "en")
#set par(justify: false, leading: 0.5em + 0.12em * d, spacing: 0.7em + 0.3em * d)
#set list(indent: 0.4em, body-indent: 0.5em, spacing: 0.4em + 0.2em * d)

#let section(title) = {
  block(above: 9pt + 6pt * d, below: 4pt + 2pt * d, {
    text(size: 1.05em, weight: "bold", fill: accent, upper(title))
    v(-0.55em)
    line(length: 100%, stroke: 0.5pt + accent)
  })
}
#let dated(left, dates) = grid(
  columns: (1fr, auto),
  column-gutter: 8pt,
  left,
  text(fill: muted, dates),
)
#let joined(parts) = parts.filter(part => part != "").join(", ")

#block(below: 6pt + 4pt * d)[
  #text(size: 2.1em, weight: "bold", cv.name)
  #if cv.headline != "" [ \ #text(size: 1.2em, fill: accent, cv.headline)]
  #if cv.contact.len() > 0 [ \ #text(size: 0.92em, fill: muted, cv.contact.join("  ·  "))]
]

#if cv.summary != "" {
  section("Summary")
  cv.summary
}

#let in_full = cv.positions.filter(position => position.highlights.len() > 0)
#let on_one_line = cv.positions.filter(position => position.highlights.len() == 0)

#if in_full.len() > 0 {
  section("Experience")
  for position in in_full {
    block(breakable: false, above: 5pt + 5pt * d, below: 0pt)[
      #dated(
        [*#position.role*#if position.company != "" [, #position.company]#if position.location != "" [ #text(fill: muted)[· #position.location]]],
        position.dates,
      )
      #v(-0.15em)
      #list(..position.highlights)
    ]
  }
}

#if on_one_line.len() > 0 {
  section("Other experience")
  for position in on_one_line {
    block(above: 3pt + 2pt * d, below: 0pt, dated(joined((position.role, position.company)), position.dates))
  }
}

#if cv.skills.len() > 0 {
  section("Skills")
  cv.skills.join("  ·  ")
}

#if cv.education.len() > 0 {
  section("Education")
  for line in cv.education { block(above: 3pt + 2pt * d, below: 0pt, line) }
}

#if cv.certifications.len() > 0 {
  section("Certifications")
  for line in cv.certifications { block(above: 3pt + 2pt * d, below: 0pt, line) }
}

#if cv.languages.len() > 0 {
  section("Languages")
  cv.languages.join("  ·  ")
}

// How many pages the CV takes, which the code reads to fit it on one.
#context [#metadata(counter(page).final().first()) <pages>]
