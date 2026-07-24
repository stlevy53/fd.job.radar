"""National Testing Network (NTN) scraper.

NTN's current-openings page groups jobs by state inside
``<div class="state-wrapper" data-state="washington">`` blocks; each opening is
a ``<div class="current-opening">`` with an ``<h6>`` title/link and a ``<p>``
holding the agency name (the street/city/state sit in an HTML comment). We keep
only Washington firefighter-family postings, then optionally enrich each with
its ``fullJobDetails.cfm`` page to extract the testing-window deadline and, for
consortium listings (e.g. "WA Fire Careers"), the member departments.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional
from urllib.parse import urljoin

from bs4 import Comment

from radar.models import NormalizedOpening, Status
from radar.scrapers.base import BaseScraper, register_scraper
from radar.scrapers._parsing import (
    classify_role_type,
    clean_text,
    find_deadline_date,
    is_firefighter_title,
    make_soup,
    parse_city_state,
    tidy_title,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://www.nationaltestingnetwork.com"
LIST_URL = f"{BASE_URL}/publicsafetyjobs/current-openings.cfm"

#: Keywords whose nearby date marks the testing-window close / deadline.
_DEADLINE_KEYWORDS = (
    "scores pulled",
    "scores will be pulled",
    "pulling scores",
    "pulled on",
    "testing deadline",
    "open window for testing",
    "window for testing",
    "open window",
    "closing date",
    "close date",
    "application deadline",
    "deadline to apply",
)

_CONSORTIUM_MARKERS = ("wafirecareers", "wa fire careers", "washington fire careers")


@register_scraper
class NationalTestingNetworkScraper(BaseScraper):
    """Scrape Washington firefighter openings from National Testing Network."""

    name = "national_testing_network"

    #: Set False in tests to skip per-opening detail fetches.
    fetch_details: bool = True

    def scrape(self) -> list[dict[str, Any]]:
        openings: list[dict[str, Any]] = []
        try:
            html = self.get(LIST_URL)
        except Exception as exc:  # noqa: BLE001
            logger.warning("NTN: failed to fetch current openings: %s", exc)
            return openings

        for card in parse_wa_openings(html):
            try:
                opening = self._build_opening(card)
            except Exception as exc:  # noqa: BLE001
                logger.warning("NTN: skipping bad opening %r: %s", card.get("title"), exc)
                continue
            if opening is not None:
                openings.append(opening)

        logger.info("NTN: parsed %d WA firefighter openings", len(openings))
        return openings

    def _build_opening(self, card: dict[str, Any]) -> Optional[dict[str, Any]]:
        title = card["title"]
        dept = card["department_name"]
        source_url = card["source_url"]
        city = card.get("city")

        testing_deadline = None
        consortium_members: list[str] = []
        detail_raw: dict[str, Any] = {}

        if self.fetch_details and source_url:
            try:
                detail_html = self.get(source_url)
                detail = parse_ntn_detail(detail_html)
                testing_deadline = detail.get("testing_deadline")
                consortium_members = detail.get("consortium_members") or []
                if not city and detail.get("city"):
                    city = detail["city"]
                detail_raw = {"updated": detail.get("updated")}
            except Exception as exc:  # noqa: BLE001
                logger.warning("NTN: detail fetch failed for %s: %s", source_url, exc)

        # Consortium detection can also come from the card text.
        card_text = card.get("text", "")
        if not consortium_members and _looks_like_consortium(card_text):
            consortium_members = _parse_consortium_members(card_text)
        if consortium_members:
            dept = "WA Fire Careers"

        status = Status.CONTINUOUS.value if not testing_deadline else Status.OPEN.value

        raw = {"agencyjobid": card.get("agencyjobid"), "original_department": card["department_name"]}
        if consortium_members:
            raw["consortium_members"] = consortium_members
        raw.update({k: v for k, v in detail_raw.items() if v})

        return NormalizedOpening(
            source=self.name,
            source_url=source_url,
            department_name=dept,
            position_title=title,
            city=city,
            state="WA",
            role_type=classify_role_type(title),
            status=status,
            testing_deadline=testing_deadline,
            raw=raw,
        ).to_dict()


# --------------------------------------------------------------------------- #
# List parsing
# --------------------------------------------------------------------------- #
def parse_wa_openings(html: str) -> list[dict[str, Any]]:
    """Return the Washington firefighter opening cards from the list page."""

    soup = make_soup(html)
    wrapper = soup.find("div", attrs={"data-state": "washington"})
    if wrapper is None:
        logger.warning("NTN: no washington state-wrapper found (page may be JS-gated)")
        return []

    cards: list[dict[str, Any]] = []
    for div in wrapper.find_all("div", class_="current-opening"):
        anchor = div.find("h6")
        anchor = anchor.find("a") if anchor else None
        if anchor is None:
            continue
        title = clean_text(anchor.get_text())
        if not is_firefighter_title(title):
            continue
        title = tidy_title(title)

        href = anchor.get("href") or ""
        source_url = urljoin(BASE_URL, href) if href else LIST_URL

        first_p = div.find("p")
        dept = clean_text(first_p.get_text()) if first_p else ""
        dept = _clean_department(dept)

        city = _city_from_comment(div)

        cards.append(
            {
                "title": title,
                "department_name": dept or title,
                "source_url": source_url,
                "city": city,
                "agencyjobid": _query_param(href, "agencyjobid"),
                "text": clean_text(div.get_text(" ")),
            }
        )
    return cards


def _clean_department(dept: str) -> str:
    """Normalize an NTN agency label like ``"BELLINGHAM, CITY OF"``."""

    dept = clean_text(dept)
    m = re.match(r"^(.*),\s*CITY OF$", dept, re.IGNORECASE)
    if m:
        return f"City of {m.group(1).title()}"
    # Title-case shouty all-caps names, keep mixed-case as-is.
    if dept.isupper():
        return dept.title().replace("Emt", "EMT")
    return dept


def _city_from_comment(div) -> Optional[str]:
    for node in div.find_all(string=lambda t: isinstance(t, Comment)):
        m = re.search(r"([A-Za-z .'\-/]+),\s*Washington", str(node))
        if m:
            city, _ = parse_city_state(f"{m.group(1)}, WA")
            return city
    return None


def _query_param(href: str, name: str) -> Optional[str]:
    m = re.search(rf"{name}=(\d+)", href or "")
    return m.group(1) if m else None


# --------------------------------------------------------------------------- #
# Detail parsing
# --------------------------------------------------------------------------- #
def parse_ntn_detail(html: str) -> dict[str, Any]:
    """Parse a ``fullJobDetails.cfm`` page for deadline + consortium info."""

    soup = make_soup(html)
    text = clean_text(soup.get_text(" "))

    result: dict[str, Any] = {
        "testing_deadline": find_deadline_date(text, _DEADLINE_KEYWORDS),
        "consortium_members": [],
        "city": None,
        "updated": None,
    }

    m = re.search(r"Updated:\s*([A-Za-z]+ \d{1,2},? \d{4}|[A-Za-z]+ \d{4})", text)
    if m:
        result["updated"] = clean_text(m.group(1))

    city_match = re.search(r"([A-Za-z .'\-/]+),\s*WASHINGTON", text, re.IGNORECASE)
    if city_match:
        city, _ = parse_city_state(f"{city_match.group(1)}, WA")
        result["city"] = city

    if _looks_like_consortium(text):
        result["consortium_members"] = _parse_consortium_members(text)

    return result


def _looks_like_consortium(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _CONSORTIUM_MARKERS)


_KNOWN_MEMBERS = (
    "Enumclaw Fire",
    "King County District 20",
    "King County Fire District 20",
    "Puget Sound Regional Fire Authority",
    "Renton Regional Fire Authority",
    "Valley Regional Fire Authority",
)


def _parse_consortium_members(text: str) -> list[str]:
    """Extract consortium member departments from free text (best effort)."""

    members: list[str] = []
    for member in _KNOWN_MEMBERS:
        if member.lower() in text.lower() and member not in members:
            members.append(member)
    return members
