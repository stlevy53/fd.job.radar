"""NEOGOV / GovernmentJobs.com scraper for larger WA city departments.

Larger Washington cities post civil-service firefighter jobs on NEOGOV portals
(``governmentjobs.com/careers/<agency>``). For each configured agency (any
``config/departments.yaml`` entry with a ``neogov_agency`` slug or a
``governmentjobs.com`` ``career_url``) we fetch the agency job listing and keep
postings whose title matches firefighter keywords.

GovernmentJobs increasingly renders its job list client-side (a Knockout SPA),
so a plain fetch may return no jobs. We prefer structured data (schema.org
``JobPosting`` JSON-LD) and fall back to server-rendered job anchors; when a
page is JS-gated and yields nothing parseable we log a warning and skip it
(returning no rows for that agency) rather than adding a headless browser.
"""

from __future__ import annotations

import logging
from typing import Any, Optional
from urllib.parse import urljoin

from radar.models import NormalizedOpening, Status
from radar.scrapers.base import BaseScraper, register_scraper
from radar.scrapers._departments import load_departments, neogov_slug
from radar.scrapers._parsing import (
    classify_role_type,
    clean_text,
    extract_job_postings,
    is_firefighter_title,
    make_soup,
    parse_city_state,
    parse_date,
    tidy_title,
)

logger = logging.getLogger(__name__)

GJ_BASE = "https://www.governmentjobs.com"


def agency_url(slug: str) -> str:
    """Return the GovernmentJobs careers URL for an agency slug."""

    return f"{GJ_BASE}/careers/{slug}?keywords=firefighter"


@register_scraper
class NeogovScraper(BaseScraper):
    """Scrape firefighter postings from configured WA NEOGOV agencies."""

    name = "neogov"

    #: Overridable in tests to avoid reading the real YAML.
    departments_path: Optional[str] = None

    def scrape(self) -> list[dict[str, Any]]:
        openings: list[dict[str, Any]] = []
        departments = load_departments(self.departments_path)

        for dept in departments:
            slug = neogov_slug(dept)
            if not slug:
                continue  # no NEOGOV presence configured -> skip
            url = agency_url(slug)
            try:
                html = self.get(url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("NEOGOV: fetch failed for %s (%s): %s", dept.get("name"), url, exc)
                continue
            try:
                rows = parse_neogov_jobs(
                    html,
                    source_name=self.name,
                    default_department=dept.get("name", ""),
                    city=dept.get("city"),
                    county=dept.get("county"),
                    page_url=url,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("NEOGOV: parse failed for %s: %s", dept.get("name"), exc)
                continue
            if not rows:
                logger.warning(
                    "NEOGOV: no firefighter postings parsed for %s (page may be JS-gated)",
                    dept.get("name"),
                )
            openings.extend(rows)

        logger.info("NEOGOV: parsed %d firefighter openings", len(openings))
        return openings


def parse_neogov_jobs(
    html: str,
    *,
    source_name: str = "neogov",
    default_department: str = "",
    city: Optional[str] = None,
    county: Optional[str] = None,
    page_url: str = "",
) -> list[dict[str, Any]]:
    """Parse firefighter postings from a GovernmentJobs agency page.

    Prefers schema.org ``JobPosting`` JSON-LD; falls back to server-rendered
    ``/jobs/`` anchors. Returns normalized opening dicts (possibly empty).
    """

    soup = make_soup(html)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1) JSON-LD JobPosting (most reliable when present).
    for jp in extract_job_postings(soup):
        title = clean_text(jp.get("title"))
        if not is_firefighter_title(title):
            continue
        loc_city, _ = parse_city_state(_jsonld_locality(jp))
        org = jp.get("hiringOrganization")
        dept = clean_text(org.get("name")) if isinstance(org, dict) else ""
        dept = dept or default_department
        url = clean_text(jp.get("url")) or page_url
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(
            NormalizedOpening(
                source=source_name,
                source_url=url,
                department_name=dept,
                position_title=title,
                city=loc_city or city,
                county=county,
                state="WA",
                role_type=classify_role_type(title),
                status=Status.OPEN.value,
                date_posted=parse_date(jp.get("datePosted")),
                application_deadline=parse_date(jp.get("validThrough")),
                raw={"neogov_agency_url": page_url},
            ).to_dict()
        )

    if out:
        return out

    # 2) Fallback: server-rendered job anchors.
    for anchor in soup.select("a[href*='/jobs/']"):
        title = clean_text(anchor.get_text())
        if not is_firefighter_title(title):
            continue
        title = tidy_title(title)
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        href = anchor.get("href") or ""
        url = urljoin(page_url or GJ_BASE, href) if href else page_url
        out.append(
            NormalizedOpening(
                source=source_name,
                source_url=url,
                department_name=default_department,
                position_title=title,
                city=city,
                county=county,
                state="WA",
                role_type=classify_role_type(title),
                status=Status.OPEN.value,
                raw={"neogov_agency_url": page_url},
            ).to_dict()
        )

    return out


def _jsonld_locality(jp: dict[str, Any]) -> Optional[str]:
    loc = jp.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else None
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, dict):
            parts = [addr.get("addressLocality"), addr.get("addressRegion")]
            return ", ".join([p for p in parts if p])
    return None
