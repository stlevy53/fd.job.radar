"""Public Safety Testing (PST) scraper.

PST is the dominant Washington firefighter-hiring aggregator. This scraper reads
two server-rendered pages:

* the firefighter positions list
  (``/career-path/positions/firefighter``) — one ``<li>`` per open position,
  each embedding a schema.org ``JobPosting`` JSON-LD block plus a human-readable
  "Testing Deadline" line and "City, ST" text; and
* the national deadlines table (``/information-center/deadlines``) — used to
  enrich vacancy counts and testing deadlines.

Everything is filtered to Washington. Parsing is JSON-LD-first (reliable) with
HTML fallbacks, and each ``<li>`` is parsed inside its own ``try`` so one bad
row never aborts the scan.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from radar.models import NormalizedOpening, Status
from radar.normalize import canonicalize_department_name
from radar.scrapers.base import BaseScraper, register_scraper
from radar.scrapers._parsing import (
    classify_role_type,
    clean_text,
    extract_int,
    extract_job_postings,
    is_firefighter_title,
    make_soup,
    parse_city_state,
    parse_date,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://www.publicsafetytesting.com"
LIST_URL = f"{BASE_URL}/career-path/positions/firefighter"
DEADLINES_URL = f"{BASE_URL}/information-center/deadlines"


@register_scraper
class PublicSafetyTestingScraper(BaseScraper):
    """Scrape Washington firefighter openings from Public Safety Testing."""

    name = "public_safety_testing"

    def scrape(self) -> list[dict[str, Any]]:
        openings: list[dict[str, Any]] = []

        try:
            list_html = self.get(LIST_URL)
        except Exception as exc:  # network/robots/etc — degrade gracefully
            logger.warning("PST: failed to fetch positions list: %s", exc)
            return openings

        deadlines = self._fetch_deadlines()

        soup = make_soup(list_html)
        items = soup.select("li.department.firefighter")
        if not items:
            # Fall back to any <li> carrying a JobPosting.
            items = [li for li in soup.find_all("li") if li.find("script", attrs={"type": "application/ld+json"})]

        for li in items:
            try:
                opening = self._parse_list_item(li, deadlines)
            except Exception as exc:  # noqa: BLE001 - isolate bad rows
                logger.warning("PST: skipping bad list item: %s", exc)
                continue
            if opening is not None:
                openings.append(opening)

        logger.info("PST: parsed %d WA firefighter openings", len(openings))
        return openings

    # ------------------------------------------------------------------ #
    # List item parsing
    # ------------------------------------------------------------------ #
    def _parse_list_item(self, li, deadlines: dict[str, dict[str, Any]]) -> Optional[dict[str, Any]]:
        postings = extract_job_postings(li)
        jp = postings[0] if postings else {}

        title = clean_text(jp.get("title")) if jp else ""
        dept = ""
        org = jp.get("hiringOrganization") if isinstance(jp, dict) else None
        if isinstance(org, dict):
            dept = clean_text(org.get("name"))

        city = state = None
        locality = _jsonld_locality(jp)
        if locality:
            city, state = parse_city_state(locality)

        # HTML fallbacks from the visible list markup.
        anchor = li.find("a", attrs={"data-position_id": True})
        label = clean_text(anchor.get_text()) if anchor else ""
        if label and (not dept or not title):
            d2, t2 = _split_label(label)
            dept = dept or d2
            title = title or t2

        if not dept or not title:
            return None
        if not is_firefighter_title(title) and "firefighter" not in dept.lower():
            return None

        # WA filter — trust JSON-LD locality; fall back to visible text.
        if state is None:
            city, state = parse_city_state(_visible_city_line(li))
        if state != "WA":
            return None

        position_id = anchor.get("data-position_id") if anchor else None
        source_url = (
            f"{LIST_URL}?preselected_position={position_id}" if position_id else LIST_URL
        )

        date_posted = parse_date(jp.get("datePosted")) if jp else None

        # Testing deadline: prefer the visible "Testing Deadline: <date>" line.
        testing_deadline = _list_testing_deadline(li)

        # Enrich from the deadlines table (vacancies + deadline).
        vacancies = None
        match = deadlines.get(_key(dept, title)) or deadlines.get(_key(dept, ""))
        if match:
            vacancies = vacancies or match.get("vacancies")
            testing_deadline = testing_deadline or match.get("deadline")

        status = Status.OPEN.value if testing_deadline else Status.CONTINUOUS.value

        return NormalizedOpening(
            source=self.name,
            source_url=source_url,
            department_name=dept,
            position_title=title,
            city=city,
            county=None,
            state="WA",
            role_type=classify_role_type(title),
            vacancies=vacancies,
            status=status,
            date_posted=date_posted,
            testing_deadline=testing_deadline,
            raw={
                "position_id": position_id,
                "jsonld_title": jp.get("title") if jp else None,
                "employment_type": jp.get("employmentType") if jp else None,
            },
        ).to_dict()

    # ------------------------------------------------------------------ #
    # Deadlines table
    # ------------------------------------------------------------------ #
    def _fetch_deadlines(self) -> dict[str, dict[str, Any]]:
        try:
            html = self.get(DEADLINES_URL)
        except Exception as exc:  # noqa: BLE001
            logger.warning("PST: failed to fetch deadlines table: %s", exc)
            return {}
        try:
            return parse_deadlines_table(html)
        except Exception as exc:  # noqa: BLE001
            logger.warning("PST: failed to parse deadlines table: %s", exc)
            return {}


def parse_deadlines_table(html: str) -> dict[str, dict[str, Any]]:
    """Parse the PST deadlines table into ``{"dept - title": {...}}``.

    Each value has ``vacancies`` (int|None), ``deadline`` (date|None), and the
    raw ``label``/``href``. The table is national; callers filter by WA
    separately (via the list page).
    """

    soup = make_soup(html)
    out: dict[str, dict[str, Any]] = {}
    for tr in soup.select("table tr"):
        cells = tr.find_all("td")
        if len(cells) < 3:
            continue
        anchor = cells[0].find("a")
        label = clean_text(anchor.get_text() if anchor else cells[0].get_text())
        if not label:
            continue
        href = anchor.get("href") if anchor else None
        vacancies = extract_int(clean_text(cells[1].get_text()))
        # The visible deadline cell is index 2; a hidden ISO cell may follow.
        deadline = parse_date(clean_text(cells[2].get_text()))
        if deadline is None and len(cells) >= 4:
            deadline = parse_date(clean_text(cells[3].get_text()))
        dept, title = _split_label(label)
        entry = {"vacancies": vacancies, "deadline": deadline, "label": label, "href": href}
        out[_key(dept, title)] = entry
        out.setdefault(_key(dept, ""), entry)
    return out


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _split_label(label: str) -> tuple[str, str]:
    """Split ``"Kirkland Fire Department - Firefighter"`` -> (dept, title)."""

    text = clean_text(label)
    for sep in (" - ", " – ", " — "):
        if sep in text:
            dept, title = text.split(sep, 1)
            return clean_text(dept), clean_text(title)
    return text, ""


def _key(dept: str, title: str) -> str:
    # Canonicalize the department so "Fire Dept" and "Fire Department" match
    # across the list page and the deadlines table.
    return f"{canonicalize_department_name(dept).lower()}|{clean_text(title).lower()}"


def _jsonld_locality(jp: dict[str, Any]) -> Optional[str]:
    if not isinstance(jp, dict):
        return None
    loc = jp.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else None
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, dict):
            return addr.get("addressLocality")
    return None


def _list_testing_deadline(li) -> Optional[Any]:
    for it in li.find_all("i"):
        text = clean_text(it.get_text())
        if text.lower().startswith("testing deadline"):
            return parse_date(text)
    # Sometimes the label sits in plain text.
    text = clean_text(li.get_text())
    if "testing deadline" in text.lower():
        idx = text.lower().index("testing deadline")
        return parse_date(text[idx : idx + 60])
    return None


def _visible_city_line(li) -> str:
    detail = li.find("div", class_="detail")
    p = detail.find("p") if detail else None
    return clean_text(p.get_text()) if p else clean_text(li.get_text())
