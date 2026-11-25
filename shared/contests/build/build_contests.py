"""Build shared/contests/co-2026.json from downloaded SOS pages (BALLOTVIEW_SPEC.md section 7.3).

Usage: python -I build_contests.py <download dir> <output json>
The download dir holds candidates.html, measures.html, drawing.xlsx from the SOS site (README.md has the
download commands). Standard library only. Stops if any contest's candidate order differs from the lot drawing.
"""
import html
import json
import re
import sys
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

RETRIEVED = "2026-11-25"
CANDIDATES_URL = "https://www.coloradosos.gov/pubs/elections/vote/generalCandidates.html"
BALLOT_ORDER_URL = "https://www.sos.state.co.us/pubs/elections/vote/generalBallotOrder.html"
MEASURES_URL = "https://www.coloradosos.gov/pubs/elections/Initiatives/ballot/contacts/2026.html"
BLUE_BOOK_PAGE = "https://content.leg.colorado.gov/publications/2026-statewide-ballot-information-booklet"
BLUE_BOOK_PDF = "https://content.leg.colorado.gov/sites/default/files/2026-blue-book-en-accessible.pdf"

# SOS office name -> (contest id stem, title, level, district contest?), in ballot order.
OFFICES = [
    ("US Senate", "us-senate", "US Senate", "federal", False),
    ("US House of Representatives", "us-house", "US House of Representatives", "federal", True),
    ("Governor", "governor", "Governor and Lieutenant Governor", "state", False),
    ("Secretary of State", "secretary-of-state", "Secretary of State", "state", False),
    ("State Treasurer", "treasurer", "State Treasurer", "state", False),
    ("Attorney General", "attorney-general", "Attorney General", "state", False),
    ("State Board of Education", "state-board-of-education", "State Board of Education", "state", True),
    ("University of Colorado Board of Regents", "cu-regent", "University of Colorado Board of Regents", "state", True),
]
# The candidate list page and the ballot disagree on a few names. The ballot wins: the name as printed on
# the Jefferson County 2026 general election sample ballot (JEFFCO SAMPLE 2026-09-30), which matches the SOS xlsx.
NAME_AS_PRINTED = {
    ("US House of Representatives", "6", "Samir Ezzeldin Witta"): "Samir Witta",
}
DRAWING_OFFICE = {"US House of Representatives": "US House", "Governor": "Governor/Lt. Governor*",
                  "University of Colorado Board of Regents": "CU Regent"}


def slugify(name):
    """Same rule as backend/app/research/contests.py."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


class CandidateRows(HTMLParser):
    """Rows of every <tbody> table: (cells, struck)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.cell, self.row, self.struck, self.in_body = [], None, None, False, False

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.in_body = True
        elif tag == "tr" and self.in_body:
            self.row, self.struck = [], False
        elif tag == "td" and self.row is not None:
            self.cell = ""
        elif tag == "span" and "line-through" in (dict(attrs).get("style") or ""):
            self.struck = True

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append(" ".join(self.cell.split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append((self.row, self.struck))
            self.row = None
        elif tag == "tbody":
            self.in_body = False

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data


class MeasureBlocks(HTMLParser):
    """Per <h3>: the h4 heading, the 60px-indented ballot title paragraphs, the table the title refers to
    (Amendment 87), and PDF/bill links."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.capture, self.buf = [], None, ""
        self.strong, self.last_strong, self.cell, self.row, self.colspan = None, "", None, None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        style = a.get("style") or ""
        if tag == "h3":
            self.blocks.append({"designation": "", "heading": "", "title": [], "table": None, "links": []})
            self.capture, self.buf = "designation", ""
        elif not self.blocks:
            return
        elif tag == "h4":
            self.capture, self.buf = "heading", ""
        elif tag == "p" and "margin-left: 60px" in style:
            self.capture, self.buf = "title", ""
        elif tag == "strong":
            self.strong = ""
        elif tag == "br" and self.strong is not None:
            self.strong += " "
        elif tag == "table" and self.blocks[-1]["title"]:
            self.blocks[-1]["table"] = {"caption": " ".join(self.last_strong.split()), "columns": [], "rows": [], "note": None}
        elif tag == "tr" and self.blocks[-1]["table"] is not None:
            self.row = []
        elif tag in ("th", "td") and self.row is not None:
            self.cell, self.colspan = "", "colspan" in a
        elif tag == "br" and self.cell is not None:
            self.cell += " "
        elif tag == "a" and a.get("href") and self.blocks[-1]["heading"]:
            self.blocks[-1]["links"].append(a["href"])

    def handle_endtag(self, tag):
        if self.capture and tag in ("h3", "h4", "p"):
            text = " ".join(self.buf.split())
            if self.capture == "title":
                self.blocks[-1]["title"].append(text)
            else:
                self.blocks[-1][self.capture] = text
            self.capture = None
        elif tag == "strong" and self.strong is not None:
            self.last_strong, self.strong = self.strong, None  # the caption when a table follows
        elif tag in ("th", "td") and self.cell is not None:
            table, text = self.blocks[-1]["table"], " ".join(self.cell.split())
            if self.colspan:
                table["note"] = text
            elif tag == "th":
                table["columns"].append(text)
            else:
                self.row.append(text)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.blocks[-1]["table"]["rows"].append(self.row)
            self.row = None
        elif tag == "table":
            self.row = None

    def handle_data(self, data):
        if self.capture:
            self.buf += data
        if self.cell is not None:
            self.cell += data
        elif self.strong is not None:
            self.strong += data


def drawing_positions(path):
    """{(office, district): {party: position}} from the SOS lot drawing workbook."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    z = zipfile.ZipFile(path)
    shared = ["".join(t.text or "" for t in si.iter("{%s}t" % ns["m"]))
              for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)]
    sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for row in sheet.findall("m:sheetData/m:row", ns):
        cells = {}
        for c in row.findall("m:c", ns):
            v = c.find("m:v", ns)
            if v is None:
                continue
            col = ord(re.match(r"[A-Z]", c.get("r")).group()) - 65
            cells[col] = shared[int(v.text)] if c.get("t") == "s" else v.text
        rows.append(cells)
    header = rows[0]
    out = {}
    for cells in rows[1:]:
        if 0 not in cells or 1 not in cells:
            continue
        out[(cells[0], cells[1])] = {header[i]: int(float(v)) for i, v in cells.items() if i >= 2}
    return out


def build_candidate_contests(src):
    parser = CandidateRows()
    parser.feed((src / "candidates.html").read_text(encoding="utf-8"))
    rows = [(cells, struck) for cells, struck in parser.rows if len(cells) == 5]
    drawing = drawing_positions(src / "drawing.xlsx")
    contests, report = [], []
    for sos_office, stem, title, level, by_district in OFFICES:
        lt_govs = [c for c, s in rows if c[1] == "Lt. Governor" and c[4] == "N" and not s]
        districts = []
        for cells, _ in rows:
            if cells[1] == sos_office and cells[2] not in districts:
                districts.append(cells[2])
        for district in sorted(districts, key=lambda d: int(d) if d.isdigit() else 0):
            people = [c for c, struck in rows
                      if c[1] == sos_office and c[2] == district and c[4] == "N" and not struck]
            skipped = [c[0] for c, struck in rows
                       if c[1] == sos_office and c[2] == district and (c[4] != "N" or struck)]
            contest_id = f"co-2026-{stem}-{district}" if by_district else f"co-2026-{stem}"
            # Ballot order check: lot drawing position within party candidates, unaffiliated last.
            positions = drawing[(DRAWING_OFFICE.get(sos_office, sos_office), district)]
            expected = sorted(people, key=lambda c: positions.get(c[3], 999))
            if [c[0] for c in expected] != [c[0] for c in people]:
                raise SystemExit(f"{contest_id}: page order differs from the lot drawing")
            candidates = []
            for listed_name, _, _, party, _ in people:
                name = NAME_AS_PRINTED.get((sos_office, district, listed_name), listed_name)
                if name != listed_name:
                    report.append(f"{contest_id}: {listed_name!r} -> {name!r} (as printed on the ballot)")
                mate = None
                if stem == "governor":
                    mates = [m for m in lt_govs if m[3] == party]
                    if len(mates) != 1:
                        raise SystemExit(f"governor: no single running mate for {party}")
                    mate = mates[0][0]
                candidates.append({"id": f"{contest_id}--{slugify(name)}", "name": name,
                                   "party": party, "running_mate": mate})
            contests.append({
                "id": contest_id, "type": "candidate", "level": level,
                "title": f"{title}, District {district}" if by_district else title,
                "number": None, "ballot_title": None, "ballot_title_table": None,
                "district": {"kind": "congressional", "id": district} if by_district else None,
                "candidates": candidates, "official_urls": [CANDIDATES_URL],
            })
            report.append(f"{contest_id}: {len(candidates)} candidates; skipped (write-in or withdrawn): {skipped or 'none'}")
    return contests, report


def build_measures(src):
    parser = MeasureBlocks()
    parser.feed((src / "measures.html").read_text(encoding="utf-8"))
    measures, report = [], []
    for block in parser.blocks:
        match = re.fullmatch(r"(Amendment|Proposition) ([0-9]+|[A-Z]+)", block["designation"])
        if not match:
            report.append(f"skipped {block['designation']!r} (not a statewide amendment or proposition)")
            continue
        kind, number = match.groups()
        short_title = re.split(r"\s+[-–]\s+", block["heading"], maxsplit=1)[1]
        if len(block["title"]) != 1:
            raise SystemExit(f"{block['designation']}: expected one ballot title paragraph, got {len(block['title'])}")
        text_urls = [html.unescape(h) for h in block["links"] if h.endswith(".pdf") or "bill_files" in h]
        text_urls = [u if u.startswith("http") else "https://www.coloradosos.gov/pubs/elections/Initiatives/" + u.removeprefix("../../")
                     for u in text_urls]
        measures.append({
            "id": f"co-2026-{kind.lower()}-{number.lower()}", "type": "measure", "level": "state",
            "title": f"{kind} {number}: {short_title}", "number": number,
            "ballot_title": block["title"][0], "ballot_title_table": block["table"],
            "district": None, "candidates": [],
            "official_urls": [MEASURES_URL, *text_urls, BLUE_BOOK_PDF],
        })
    return measures, report


def main(src_dir, out_path):
    src = Path(src_dir)
    candidate_contests, report_a = build_candidate_contests(src)
    measures, report_b = build_measures(src)
    data = {
        "schema_version": 1,
        "election": {"date": "2026-11-03", "name": "2026 Colorado General Election"},
        "sources": [
            {"name": "Colorado SOS, 2026 General Election Official Candidate List", "url": CANDIDATES_URL, "retrieved_at": RETRIEVED},
            {"name": "Colorado SOS, 2026 General Election Ballot Order for Major & Minor Party Candidates", "url": BALLOT_ORDER_URL, "retrieved_at": RETRIEVED},
            {"name": "Colorado SOS, Amendments and Propositions on the 2026 Ballot", "url": MEASURES_URL, "retrieved_at": RETRIEVED},
            {"name": "Colorado Legislative Council, 2026 State Ballot Information Booklet (Blue Book)", "url": BLUE_BOOK_PAGE, "retrieved_at": RETRIEVED},
        ],
        "contests": candidate_contests + measures,
    }
    Path(out_path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n".join(report_a + report_b))
    print(f"wrote {len(candidate_contests)} candidate contests and {len(measures)} measures")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
