"""Tests for the Public Safety Testing scraper parser (fixture-based)."""

from __future__ import annotations

from datetime import date

from conftest import FakeGetMixin, load_fixture

from radar.scrapers.public_safety_testing import (
    DEADLINES_URL,
    LIST_URL,
    PublicSafetyTestingScraper,
    parse_deadlines_table,
)


class FakePST(FakeGetMixin, PublicSafetyTestingScraper):
    url_map = {
        LIST_URL: load_fixture("pst_list.html"),
        DEADLINES_URL: load_fixture("pst_deadlines.html"),
    }


def _by_dept(rows, name):
    return next(r for r in rows if r["department_name"] == name)


def test_pst_scrape_filters_to_wa():
    rows = FakePST(respect_robots=False, cache_ttl=0).scrape()
    depts = {r["department_name"] for r in rows}
    assert "Kirkland Fire Department" in depts
    assert "Vancouver Fire Dept" in depts
    # Colorado row must be filtered out.
    assert all("Monument" not in d for d in depts)
    assert len(rows) == 2


def test_pst_kirkland_fields():
    rows = FakePST(respect_robots=False, cache_ttl=0).scrape()
    k = _by_dept(rows, "Kirkland Fire Department")
    assert k["source"] == "public_safety_testing"
    assert k["position_title"] == "Firefighter"
    assert k["city"] == "Kirkland"
    assert k["state"] == "WA"
    assert k["role_type"] == "entry"
    assert k["status"] == "open"
    assert k["testing_deadline"] == date(2026, 8, 14)
    assert k["vacancies"] == 2  # enriched from deadlines table
    assert k["date_posted"] == date(2026, 5, 1)
    assert "preselected_position=37" in k["source_url"]


def test_pst_lateral_role_and_deadline_enrichment():
    rows = FakePST(respect_robots=False, cache_ttl=0).scrape()
    v = _by_dept(rows, "Vancouver Fire Dept")
    assert v["role_type"] == "lateral"
    # Deadline back-filled from deadlines table despite "Dept" vs "Department".
    assert v["testing_deadline"] == date(2026, 9, 30)
    # "Est. Hiring List" is not an integer -> vacancies stays None.
    assert v["vacancies"] is None


def test_parse_deadlines_table_standalone():
    table = parse_deadlines_table(load_fixture("pst_deadlines.html"))
    key = "kirkland fire department|firefighter"
    assert table[key]["vacancies"] == 2
    assert table[key]["deadline"] == date(2026, 8, 14)
