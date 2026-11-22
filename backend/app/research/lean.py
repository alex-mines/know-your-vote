"""Source kind and political lean by domain (RESEARCH_SPEC.md sections 8.3 and 8.4).

The table is backend/data/source_lean.json. Leans come only from AllSides Media Bias Ratings (CC BY-NC 4.0,
attribution in the file); every other entry is `unrated`, which means no rating exists, not center.

Lookup takes a URL or a bare domain, lowercases the host and tries it and then each parent domain, so the
most specific entry wins: finance.yahoo.com beats yahoo.com, and leg.colorado.gov falls back to the `gov`
entry. An entry can also rate sections of a site by path segment (nytimes.com/.../opinion/... is rated as
New York Times (Opinion)). A domain that is not in the table gets kind None and lean `unrated`.
"""

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "source_lean.json"

LEANS = ("left", "lean_left", "center", "lean_right", "right", "unrated")
KINDS = ("official", "nonpartisan_reference", "campaign", "news", "advocacy", "other")
UNRATED = "unrated"
NO_PROVENANCE = "none"
ALLSIDES = "allsides"
ALLSIDES_URL_PREFIX = "https://www.allsides.com/news-source/"

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*")


class LeanTableError(ValueError):
    """The lean table file is malformed. Raised at load time, never during lookup."""


@dataclass(frozen=True)
class LeanInfo:
    domain: str  # the normalized host that was looked up, "" when the input had no usable host
    matched: str | None  # the table entry that matched, None when nothing did
    outlet: str | None
    kind: str | None  # None when the domain is not in the table
    lean: str
    provenance: str  # "AllSides, checked 2026-11-12" or "none"
    rating_url: str | None

    def for_model(self) -> dict:
        """The get_source_lean tool result."""
        return {
            "domain": self.domain,
            "outlet": self.outlet,
            "kind": self.kind,
            "lean": self.lean,
            "provenance": self.provenance,
        }


def split_target(value: str) -> tuple[str, list[str]]:
    """Host and lowercased path segments of a URL or bare domain. ("", []) when there is no usable host."""
    value = (value or "").strip()
    if "://" not in value:
        value = "//" + value
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
    except ValueError:
        return "", []
    host = host.rstrip(".")
    if not _HOST.fullmatch(host):
        return "", []
    segments = [segment.lower() for segment in parts.path.split("/") if segment]
    return host, segments


def parent_domains(host: str) -> list[str]:
    """The host and each parent down to the top-level label, most specific first."""
    labels = host.split(".")
    return [".".join(labels[i:]) for i in range(len(labels))]


class LeanTable:
    def __init__(self, data: Mapping):
        checked = data.get("checked")
        try:
            date.fromisoformat(checked)
        except (TypeError, ValueError):
            raise LeanTableError(f"'checked' must be an ISO date, got {checked!r}") from None
        self.checked: str = checked
        self.attribution: str = data.get("attribution") or ""
        self.attribution_url: str = data.get("attribution_url") or ""
        self._entries: dict[str, dict] = {}
        for entry in data.get("entries") or []:
            self._add(entry)
        if any(e.get("provenance") == ALLSIDES for e in self._entries.values()) and not self.attribution:
            raise LeanTableError("AllSides ratings require the 'attribution' text (CC BY-NC 4.0)")

    @classmethod
    def load(cls, path: str | Path | None = None) -> "LeanTable":
        path = Path(path or os.environ.get("KYV_SOURCE_LEAN_PATH") or DEFAULT_PATH)
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def __len__(self) -> int:
        return len(self._entries)

    def _add(self, entry: Mapping) -> None:
        domain = entry.get("domain")
        if not isinstance(domain, str) or not _HOST.fullmatch(domain):
            raise LeanTableError(f"bad domain {domain!r}")
        if domain in self._entries:
            raise LeanTableError(f"duplicate domain {domain}")
        if entry.get("kind") not in KINDS:
            raise LeanTableError(f"{domain}: kind must be one of {KINDS}")
        lean = entry.get("lean", UNRATED)
        provenance = entry.get("provenance", NO_PROVENANCE)
        if lean not in LEANS:
            raise LeanTableError(f"{domain}: lean must be one of {LEANS}")
        if provenance not in (ALLSIDES, NO_PROVENANCE):
            raise LeanTableError(f"{domain}: provenance must be '{ALLSIDES}' or '{NO_PROVENANCE}'")
        # A lean is only ever a copied rating: no rating without a source, no source without a rating.
        if (lean == UNRATED) != (provenance == NO_PROVENANCE):
            raise LeanTableError(f"{domain}: a lean needs provenance '{ALLSIDES}', and only a lean may have it")
        if provenance == ALLSIDES:
            _check_rating_url(domain, entry.get("rating_url"))
        sections = entry.get("sections") or []
        if sections and provenance != ALLSIDES:
            raise LeanTableError(f"{domain}: only rated entries may rate sections")
        for section in sections:
            segments = section.get("segments")
            if not segments or not all(isinstance(s, str) and s == s.lower() and "/" not in s for s in segments):
                raise LeanTableError(f"{domain}: section segments must be lowercase path segments")
            if section.get("lean") not in LEANS or section.get("lean") == UNRATED:
                raise LeanTableError(f"{domain}: section lean must be a rating")
            _check_rating_url(domain, section.get("rating_url"))
        self._entries[domain] = {**entry, "lean": lean, "provenance": provenance, "sections": sections}

    def lookup(self, url_or_domain: str) -> LeanInfo:
        host, segments = split_target(url_or_domain)
        if host:
            for candidate in parent_domains(host):
                entry = self._entries.get(candidate)
                if entry is not None:
                    return self._info(host, candidate, entry, segments)
        return LeanInfo(host, None, None, None, UNRATED, NO_PROVENANCE, None)

    def _info(self, host: str, matched: str, entry: dict, segments: list[str]) -> LeanInfo:
        rated = {"outlet": entry.get("outlet"), "lean": entry["lean"], "rating_url": entry.get("rating_url")}
        for section in entry["sections"]:
            if any(s in segments for s in section["segments"]):
                rated = {
                    "outlet": section.get("outlet") or rated["outlet"],
                    "lean": section["lean"],
                    "rating_url": section["rating_url"],
                }
                break
        provenance = (
            f"AllSides, checked {entry.get('checked') or self.checked}"
            if entry["provenance"] == ALLSIDES
            else NO_PROVENANCE
        )
        return LeanInfo(host, matched, rated["outlet"], entry["kind"], rated["lean"], provenance, rated["rating_url"])

    def source_meta(self, url: str, model_kind: str | None = None) -> dict:
        """Kind and lean for one cited source, as compute_balance() reads them. The table's kind wins over
        the kind the model gave, so the model cannot move a rated outlet in or out of the balance count.
        Domains not in the table keep the model's kind, but are always unrated, so they never count."""
        info = self.lookup(url)
        kind = info.kind or (model_kind if model_kind in KINDS else "other")
        return {"kind": kind, "lean": info.lean}


def _check_rating_url(domain: str, url) -> None:
    if not isinstance(url, str) or not url.startswith(ALLSIDES_URL_PREFIX):
        raise LeanTableError(f"{domain}: rated entries need an AllSides rating_url")


@lru_cache(maxsize=1)
def default_table() -> LeanTable:
    return LeanTable.load()


def get_source_lean(url_or_domain: str) -> dict:
    """The get_source_lean tool: {domain, outlet, kind, lean, provenance}."""
    return default_table().lookup(url_or_domain).for_model()
