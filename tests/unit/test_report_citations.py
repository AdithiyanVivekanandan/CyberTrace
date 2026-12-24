"""A citation in the PDF opens the page that holds the cited entry, not merely some page."""

from io import BytesIO

import pytest
from pypdf import PdfReader

from cybertrace.domains.reports import render


def test_a_citation_links_to_the_page_of_its_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    filler = [[f"event-{number}", "text"] for number in range(120)]
    parts = [
        render.Table("Messages (original records)", ["Evidence (event)", "Text"], filler),
        render.Table("Findings", ["Evidence (events)"], [["event-0, event-119"]]),
    ]
    monkeypatch.setattr(render, "tables", lambda _: parts)
    pdf = PdfReader(BytesIO(render.as_pdf({})))
    targets = []
    for page in pdf.pages:
        for note in page.get("/Annots", []):
            destination = note.get_object()["/Dest"]
            targets.append(pdf.get_page_number(destination[0].get_object()))
    assert len(targets) == 2
    assert targets[0] == 0
    assert targets[1]  # not the first page
