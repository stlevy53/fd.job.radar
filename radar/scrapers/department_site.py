"""Generic per-department career-page scraper (gap-fill).

For every ``config/departments.yaml`` entry that has a ``career_url`` (and isn't
already handled by NEOGOV), fetch the page and try to detect an *open*
firefighter posting:

1. schema.org ``JobPosting`` JSON-LD with a firefighter title (most reliable); or
2. a keyword heuristic — the page must mention "firefighter" AND a hiring signal
   ("now hiring", "accepting applications", "recruitment", "lateral", "entry
   level", ...). Only then do we emit a single best-effort opening.

This is deliberately conservative: no signal -> emit nothing (avoid false
positives). ``source_url`` is always the department's own career URL.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from radar.models import NormalizedOpening, Status
from radar.scrapers.base import BaseScraper, register_scraper
from radar.scrapers._departments import load_departments
from radar.scrapers._parsing import (
    classify_role_type,
    clean_text,
    extract_job_postings,
    find_deadline_date,
    is_firefighter_title,
    make_soup,
    parse_date,
)

logger = logging.getLogger(__name__)

#: Signals that a firefighter mention is about active hiring.
_HIRING_SIGNALS = (
    "now hiring",
    "accepting applications",
    "application",
    "recruitment",
    "recruit",
    "lateral",
    "entry level",
    "entry-level",
    "join our team",
    "open until filled",
    "hiring",
    "apply",
    "career opportunit",
    "job opening",
)

_DEADLINE_KEYWORDS = (
    "deadline",
    "closes",
    "closing",
    "apply by",
    "application deadline",
    "open until",
)

# career_urls handled by other scrapers (skip to avoid duplicates).
_SKIP_HOSTS = ("governmentjobs.com", "publicsafetytesting.com", "nationaltestingnetwork.com")


@register_scraper
class DepartmentSiteScraper(BaseScraper):
    """Best-effort scraper over departments' own career pages."""

    name = "department_site"

    #: Overridable in tests.
    departments_path: Optional[str] = None

    def scrape(self) -> list[dict[str, Any]]:
        openings: list[dict[str, Any]] = []
        for dept in load_departments(self.departments_path):
            url = clean_text(dept.get("career_url"))
            if not url or any(h in url for h in _SKIP_HOSTS):
                continue
            try:
                html = self.get(url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("dept_site: fetch failed for %s (%s): %s", dept.get("name"), url, exc)
                continue
            try:
                rows = parse_department_page(
                    html,
                    source_name=self.name,
                    department_name=dept.get("name", ""),
                    city=dept.get("city"),
                    county=dept.get("county"),
                    url=url,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("dept_site: parse failed for %s: %s", dept.get("name"), exc)
                continue
            openings.extend(rows)

        logger.info("dept_site: parsed %d firefighter openings", len(openings))
        return openings


def parse_department_page(
    html: str,
    *,
    source_name: str = "department_site",
    department_name: str = "",
    city: Optional[str] = None,
    county: Optional[str] = None,
    url: str = "",
) -> list[dict[str, Any]]:
    """Return firefighter openings detected on a department career page (0..n)."""

    soup = make_soup(html)

    # 1) Structured JobPosting JSON-LD.
    jsonld_rows: list[dict[str, Any]] = []
    for jp in extract_job_postings(soup):
        title = clean_text(jp.get("title"))
        if not is_firefighter_title(title):
            continue
        jsonld_rows.append(
            NormalizedOpening(
                source=source_name,
                source_url=clean_text(jp.get("url")) or url,
                department_name=department_name or _org_name(jp),
                position_title=title,
                city=city,
                county=county,
                state="WA",
                role_type=classify_role_type(title),
                status=Status.OPEN.value,
                date_posted=parse_date(jp.get("datePosted")),
                application_deadline=parse_date(jp.get("validThrough")),
                raw={"via": "jsonld", "career_url": url},
            ).to_dict()
        )
    if jsonld_rows:
        return jsonld_rows

    # 2) Keyword heuristic.
    text = clean_text(soup.get_text(" "))
    low = text.lower()
    if not is_firefighter_title(text):
        return []
    if not any(sig in low for sig in _HIRING_SIGNALS):
        return []

    title = _guess_title(low)
    deadline = find_deadline_date(text, _DEADLINE_KEYWORDS)
    status = Status.OPEN.value if deadline else Status.CONTINUOUS.value

    return [
        NormalizedOpening(
            source=source_name,
            source_url=url,
            department_name=department_name,
            position_title=title,
            city=city,
            county=county,
            state="WA",
            role_type=classify_role_type(title),
            status=status,
            application_deadline=deadline,
            raw={"via": "keyword", "career_url": url},
        ).to_dict()
    ]


def _guess_title(low: str) -> str:
    if "lateral" in low:
        return "Lateral Firefighter"
    if "entry level" in low or "entry-level" in low:
        return "Entry-Level Firefighter"
    if re.search(r"firefighter[\s/]*paramedic", low):
        return "Firefighter/Paramedic"
    return "Firefighter"


def _org_name(jp: dict[str, Any]) -> str:
    org = jp.get("hiringOrganization")
    if isinstance(org, dict):
        return clean_text(org.get("name"))
    return ""
