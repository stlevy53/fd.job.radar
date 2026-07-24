"""Tests for the National Testing Network scraper (fixture-based)."""

from __future__ import annotations

from datetime import date

from conftest import FakeGetMixin, load_fixture

from radar.scrapers.national_testing_network import (
    BASE_URL,
    LIST_URL,
    NationalTestingNetworkScraper,
    parse_ntn_detail,
    parse_wa_openings,
)

ABERDEEN_DETAIL = (
    f"{BASE_URL}/publicsafetyjobs/fullJobDetails.cfm?agentid=1070&jobid=2&agencyjobid=1784"
)
VRFA_DETAIL = (
    f"{BASE_URL}/publicsafetyjobs/fullJobDetails.cfm?agentid=1157&jobid=2&agencyjobid=2138"
)


class FakeNTN(FakeGetMixin, NationalTestingNetworkScraper):
    url_map = {
        LIST_URL: load_fixture("ntn_list.html"),
        ABERDEEN_DETAIL: load_fixture("ntn_detail_window.html"),
        VRFA_DETAIL: load_fixture("ntn_detail.html"),
    }


def test_parse_wa_openings_filters_state_and_role():
    cards = parse_wa_openings(load_fixture("ntn_list.html"))
    titles = [c["title"] for c in cards]
    # Alabama police officer excluded (wrong state), Seattle police recruit
    # excluded (not firefighter).
    assert "Firefighter/Paramedic" in titles
    assert "Entry Level Firefighter" in titles
    assert all("POLICE" not in t.upper() for t in titles)
    assert len(cards) == 2


def test_ntn_city_from_comment():
    cards = parse_wa_openings(load_fixture("ntn_list.html"))
    aberdeen = next(c for c in cards if "Paramedic" in c["title"])
    assert aberdeen["city"] == "Aberdeen"


def test_ntn_scrape_enriches_deadline_and_consortium():
    rows = FakeNTN(respect_robots=False, cache_ttl=0).scrape()
    assert len(rows) == 2

    aberdeen = next(r for r in rows if r["city"] == "Aberdeen")
    assert aberdeen["source"] == "national_testing_network"
    assert aberdeen["testing_deadline"] == date(2026, 8, 16)  # window close
    assert aberdeen["status"] == "open"

    consortium = next(r for r in rows if r["department_name"] == "WA Fire Careers")
    assert consortium["testing_deadline"] == date(2026, 8, 24)
    assert consortium["role_type"] == "entry"


def test_parse_ntn_detail_window_and_members():
    detail = parse_ntn_detail(load_fixture("ntn_detail.html"))
    assert detail["testing_deadline"] == date(2026, 8, 24)
    assert "Valley Regional Fire Authority" in detail["consortium_members"]
    assert "Renton Regional Fire Authority" in detail["consortium_members"]

    window = parse_ntn_detail(load_fixture("ntn_detail_window.html"))
    assert window["testing_deadline"] == date(2026, 8, 16)
