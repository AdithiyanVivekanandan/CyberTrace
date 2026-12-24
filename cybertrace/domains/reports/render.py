"""Turns a frozen document into files. Nothing here reads the database or the clock.

One list of tables feeds the PDF, the CSV and the spreadsheet, so they say the same things. Every
row names what it rests on: event IDs for messages, observation IDs for what was built on them.
"""

import csv
import io
import json
import re
import warnings
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from cybertrace.domains.reports.document import Document

with warnings.catch_warnings():
    # Pillow is left out on purpose (see pyproject.toml). Our reports hold no images.
    warnings.filterwarnings("ignore", "Pillow could not be imported", UserWarning)
    from fpdf import FPDF, FontFace

FIXED_TIME = (2000, 1, 1, 0, 0, 0)  # So that the same document gives the same bytes.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
CELL_LIMIT = 32_000  # A spreadsheet cell holds no more.
FONTS = Path(__file__).parent / "fonts"
FONT_NAMES = ["NotoSans", "NotoSansTamil", "NotoSansDevanagari"]  # The first is the main one.
PDF_CHUNK = 600
UNREVIEWED = "AI, unreviewed"
# Tables whose first column is the ID of a piece of evidence: citations of it link there.
ENTRIES = ("Messages (original records)", "Extracted identifiers", "Associated accounts")


@dataclass(frozen=True)
class Table:
    title: str
    headers: list[str]
    rows: list[list[str]]


def cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(cell(item) for item in value)
    return str(value)


def table(title: str, columns: Mapping[str, str], rows: Iterable[Mapping[str, Any]]) -> Table:
    """columns maps a heading to the key of a row."""
    return Table(
        title, list(columns), [[cell(row.get(k)) for k in columns.values()] for row in rows]
    )


def tables(document: Document) -> list[Table]:
    case = document["case"]
    complete = "complete" if document["coverage_complete"] else "INCOMPLETE: partial preview only"
    facts = [
        {"field": name, "value": value}
        for name, value in [
            ("Case reference", case["case_ref"]),
            ("Title", case["title"]),
            ("Workspace", case["workspace"]),
            ("Content frozen at", document["frozen_at"]),
            ("Coverage", complete),
        ]
    ]
    profiles = document["profiles"]
    statements = [
        dict(assertion, account_id=p["account_id"], status=UNREVIEWED)
        for p in profiles
        for assertion in p["assertions"]
    ]
    categories = [
        dict(p["assessment"], account_id=p["account_id"], status=UNREVIEWED) for p in profiles
    ]
    questions = [
        {"account_id": p["account_id"], "question": question}
        for p in profiles
        for question in p["open_questions"]
    ]
    links = [
        dict(link, hint="review hint only" if link["strength"] == "weak" else "lead, not identity")
        for link in document["links"]
    ]
    patterns = [
        dict(pattern, status=UNREVIEWED, run_id=run["run_id"])
        for run in document["patterns"]
        for pattern in run["output"].get("patterns", [])
    ]
    return [
        table("Case information", {"Field": "field", "Value": "value"}, facts),
        table(
            "Platforms",
            {
                "Platform": "provider",
                "Account": "account_ref",
                "Environment": "environment",
                "Integration status": "auth_state",
                "Verified live": "verified_live_at",
            },
            document["platforms"],
        ),
        table(
            "Conversations",
            {
                "Engagement": "engagement_id",
                "Status": "mode",
                "Objective": "objective",
                "Allowed": "allowed_actions",
                "Expires": "expires_at",
            },
            document["engagements"],
        ),
        table(
            "Accounts",
            {
                "Account": "account_id",
                "Platform": "provider",
                "Identifier": "provider_account_ref",
                "Kind": "kind",
            },
            document["accounts"],
        ),
        table(
            "Messages (original records)",
            {
                "Evidence (event)": "event_id",
                "Time": "at",
                "Kind": "kind",
                "From": "origin",
                "Text": "text",
                "SHA-256": "sha256",
            },
            document["messages"],
        ),
        table(
            "AI actions",
            {
                "Proposal": "proposal_id",
                "Time": "created_at",
                "Action": "action",
                "Status": "status",
                "Reasons": "reasons",
                "Draft (AI)": "draft_text",
            },
            document["proposals"],
        ),
        table(
            "Sends and failures",
            {
                "Send": "dispatch_id",
                "Time": "created_at",
                "By": "origin",
                "Kind": "kind",
                "Status": "status",
                "Note": "reconcile_note",
                "Text": "content_text",
            },
            document["sends"],
        ),
        table(
            "Investigator commands",
            {
                "Engagement": "engagement_id",
                "Command": "command",
                "By": "actor_user_id",
                "Reason": "reason",
                "Time": "at",
            },
            document["commands"],
        ),
        table(
            "Extracted identifiers",
            {
                "Observation": "observation_id",
                "Type": "obs_type",
                "Value as written": "raw_value",
                "Claim": "claim_type",
                "Polarity": "polarity",
                "Said by": "speaker_role",
                "Verification": "review_state",
                "Evidence (events)": "event_ids",
            },
            document["observations"],
        ),
        table(
            "Associated accounts",
            {
                "Link": "link_id",
                "Account": "account_a",
                "Other account": "account_b",
                "Relation": "relation_type",
                "Strength": "strength",
                "Read as": "hint",
                "Verification": "status",
                "Evidence (observations)": "observation_ids",
            },
            links,
        ),
        table(
            "Behavioural findings",
            {
                "Pattern": "pattern",
                "Finding": "explanation",
                "Evidence (events)": "source_turn_ids",
                "Status": "status",
                "Agent run": "run_id",
            },
            patterns,
        ),
        table(
            "Fraud classification",
            {
                "Account": "account_id",
                "Suggested category": "category",
                "Reasons": "rationale",
                "Evidence (observations)": "observation_ids",
                "Status": "status",
            },
            categories,
        ),
        table(
            "Account profiles",
            {
                "Account": "account_id",
                "Section": "section",
                "Statement": "statement",
                "Evidence (observations)": "observation_ids",
                "Evidence (links)": "link_ids",
                "Status": "status",
            },
            statements,
        ),
        table(
            "Websites",
            {"URL": "url", "Approved": "approved_at", "Revoked": "revoked_at"},
            document["sources"],
        ),
        table(
            "Investigator remarks",
            {
                "About": "target_kind",
                "ID": "target_id",
                "Remark": "body",
                "Follow-up": "is_follow_up",
                "Time": "at",
            },
            document["remarks"],
        ),
        table(
            "Open questions (unverified)",
            {"Account": "account_id", "Question": "question"},
            questions,
        ),
    ]


def as_json(document: Document) -> bytes:
    return json.dumps(document, ensure_ascii=False, sort_keys=True, indent=1).encode()


def harmless(value: str) -> str:
    """A spreadsheet must show the text, never run it. The stored evidence stays as it is."""
    value = "".join(c for c in value if c in "\t\n\r" or ord(c) >= 32)[:CELL_LIMIT]
    return "'" + value if value.startswith(FORMULA_STARTS) else value


def as_csv(document: Document) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    for part in tables(document):
        writer.writerow([part.title])
        writer.writerow(part.headers)
        writer.writerows([[harmless(value) for value in row] for row in part.rows])
        writer.writerow([])
    return out.getvalue().encode("utf-8-sig")


def fixed_zip(files: Iterable[tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return out.getvalue()


def as_xlsx(document: Document) -> bytes:
    book = Workbook()
    book.remove(book.active)  # type: ignore[arg-type]
    for part in tables(document):
        sheet = book.create_sheet(part.title[:31])
        sheet.append(part.headers)
        for row in part.rows:
            sheet.append([harmless(value) for value in row])
    out = io.BytesIO()
    book.save(out)
    # The library stamps the current time into the file. Writing the parts again removes it.
    with zipfile.ZipFile(out) as archive:
        parts = [(name, archive.read(name)) for name in archive.namelist()]
    stamp = re.compile(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
    return fixed_zip(
        (name, stamp.sub(b"2000-01-01T00:00:00Z", data) if name == "docProps/core.xml" else data)
        for name, data in parts
    )


def pdf_rows(part: Table) -> Iterable[list[str]]:
    """A row cannot be taller than a page, so a long value goes on in further rows."""
    yield part.headers
    for row in part.rows:
        pieces = [
            value.split(", ")  # One cited ID to a cell, so each has its own link.
            if header.startswith("Evidence (") and header.endswith("s)")
            else [value[at : at + PDF_CHUNK] for at in range(0, len(value), PDF_CHUNK)]
            for header, value in zip(part.headers, row, strict=True)
        ]
        for line in range(max(1, *map(len, pieces))):
            yield [column[line] if line < len(column) else "" for column in pieces]


class LinkedPdf(FPDF):
    """An internal link gets its target where the cited entry is drawn."""

    anchors: dict[str, int]

    # Any: the arguments are passed through to fpdf untouched.
    def multi_cell(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        target = self.anchors.get(kwargs.get("text", ""))
        if target and not kwargs.get("link"):
            self.set_link(target, y=self.y, page=self.page)
        return super().multi_cell(*args, **kwargs)


def as_pdf(document: Document) -> bytes:
    """Cell text is drawn as it is: no markup in it is read."""
    pdf = LinkedPdf(orientation="L", unit="pt", format="A4")
    pdf.set_creation_date(datetime(2000, 1, 1, tzinfo=UTC))
    pdf.set_margins(24, 24)
    for name in FONT_NAMES:
        pdf.add_font(name, fname=FONTS / f"{name}-Regular.ttf")
    pdf.set_fallback_fonts(FONT_NAMES[1:])
    pdf.set_text_shaping(True)
    pdf.add_page()
    parts = tables(document)
    pdf.anchors = {
        row[0]: pdf.add_link() for part in parts if part.title in ENTRIES for row in part.rows
    }
    for part in parts:
        pdf.set_font(FONT_NAMES[0], size=11)
        pdf.multi_cell(0, 18, part.title, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(FONT_NAMES[0], size=6.5)
        if not part.rows:
            pdf.multi_cell(0, 9, "None recorded.", new_x="LMARGIN", new_y="NEXT")
            continue
        heading = FontFace(emphasis="", fill_color=(230, 230, 230))
        with pdf.table(line_height=9, text_align="LEFT", padding=2, headings_style=heading) as grid:
            for row in pdf_rows(part):
                cells = grid.row()
                for column, value in enumerate(row):
                    shown = "".join(c for c in value if c in "\t\n" or ord(c) >= 32)
                    entry = column == 0 and part.title in ENTRIES
                    cells.cell(shown, link=None if entry else pdf.anchors.get(shown))
        pdf.ln(8)
    return bytes(pdf.output())
