"""The research date: sources only from before election day (RESEARCH_SPEC.md section 8.8).

Know Your Vote simulates the lead-up to the Colorado 2026 general election, so research builds and the chat
use only what a voter could have read before election day. Three layers keep later pages out:
1. Search asks the provider for pages published before the cutoff, and drops any result dated on or after it.
2. fetch_page refuses a page whose publish date is on or after the cutoff, or whose text gives a full date
   after it (up to the day it was fetched). That catches undated pages that report results, such as county
   results PDFs stamped "11/4/2026 2:15:39 AM". Future dates that pre-election pages mention for other reasons
   (a tax that starts January 1, 2027) are after the fetch date, so they do not count.
3. The prompts give the research date and tell the model not to report results.

KYV_SOURCES_BEFORE sets the cutoff (an ISO date, exclusive); "off" turns it off. Default: election day.
"""

import os
import re
from datetime import date, timedelta

ELECTION_DAY = date(2026, 11, 3)

_MONTHS = {
    name: number
    for number, names in enumerate(
        [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",), ("jun", "june"),
         ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
         ("dec", "december")],
        start=1,
    )
    for name in names
}
_MONTH_NAME = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATES = re.compile(
    rf"\b(?:(?P<month>{_MONTH_NAME})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})"
    r"|(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4})"
    r"|(?P<iy>\d{4})-(?P<im>\d{2})-(?P<id>\d{2}))\b",
    re.IGNORECASE,
)


def sources_before() -> date | None:
    """The configured cutoff (exclusive), or None when it is turned off."""
    value = os.environ.get("KYV_SOURCES_BEFORE", "").strip().lower()
    if value == "off":
        return None
    return date.fromisoformat(value) if value else ELECTION_DAY


def research_date(cutoff: date) -> date:
    """The day the research is written as of: the day before the cutoff."""
    return cutoff - timedelta(days=1)


def parse_day(value: str | None) -> date | None:
    """The calendar date at the start of an ISO date or timestamp ("2026-10-15", "2026-10-15T12:00:00Z")."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def published_after(value: str | None, cutoff: date | None) -> bool:
    """True when a publish date is known and on or after the cutoff."""
    day = parse_day(value)
    return cutoff is not None and day is not None and day >= cutoff


def later_date_in(text: str, cutoff: date, until: date) -> date | None:
    """The first full date in the text after the cutoff day and on or before `until` (the fetch date), or None.
    Election day itself is allowed: pre-election pages name it all the time."""
    for match in _DATES.finditer(text):
        try:
            if match["month"]:
                found = date(int(match["year"]), _MONTHS[match["month"].lower()], int(match["day"]))
            elif match["m"]:
                found = date(int(match["y"]), int(match["m"]), int(match["d"]))
            else:
                found = date(int(match["iy"]), int(match["im"]), int(match["id"]))
        except ValueError:
            continue
        if cutoff < found <= until:
            return found
    return None
