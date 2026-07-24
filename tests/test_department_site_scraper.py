"""Tests for the generic per-department site scraper (fixture-based)."""

from __future__ import annotations

from datetime import date

from conftest import FakeGetMixin, load_fixture

from radar.scrapers.department_site import DepartmentSiteScraper, parse_department_page


def test_department_jsonld():
    rows = parse_department_page(
        load_fixture("dept_jsonld.html"),
        department_name="Example Fire Department",
        city="Exampleton",
        county="Pierce",
        url="https://examplefd.example.org/careers",
    )
    assert len(rows) == 1
    r = rows[0]
    assert r["position_title"] == "Entry-Level Firefighter/Paramedic"
    assert r["role_type"] == "entry"
    assert r["application_deadline"] == date(2026, 7, 31)
    assert r["raw_json"] and "jsonld" in r["raw_json"]


def test_department_keyword_heuristic():
    rows = parse_department_page(
        load_fixture("dept_keyword.html"),
        department_name="Keyword Fire Department",
        city="Keyville",
        county="King",
        url="https://keyfd.example.org/careers",
    )
    assert len(rows) == 1
    r = rows[0]
    # "lateral" appears -> lateral title/role.
    assert r["role_type"] == "lateral"
    assert r["application_deadline"] == date(2026, 9, 15)
    assert r["status"] == "open"
    assert r["source_url"] == "https://keyfd.example.org/careers"


def test_department_no_signal_emits_nothing():
    rows = parse_department_page(
        load_fixture("dept_nosignal.html"),
        department_name="Quiet Fire District",
        url="https://quietfd.example.org/",
    )
    assert rows == []


def test_department_scrape_skips_aggregator_urls(departments_yaml):
    class FakeDept(FakeGetMixin, DepartmentSiteScraper):
        departments_path = departments_yaml
        url_map = {
            "https://examplefd.example.org/careers": load_fixture("dept_jsonld.html"),
            "https://quietfd.example.org/": load_fixture("dept_nosignal.html"),
        }

    rows = FakeDept(respect_robots=False, cache_ttl=0).scrape()
    # governmentjobs.com career_url is skipped (NEOGOV owns it); Example emits 1;
    # Quiet emits 0.
    assert len(rows) == 1
    assert rows[0]["department_name"] == "Example Fire Department"
