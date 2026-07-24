"""Tests for the NEOGOV / GovernmentJobs scraper (fixture-based)."""

from __future__ import annotations

from datetime import date

from conftest import FakeGetMixin, load_fixture

from radar.scrapers.neogov import NeogovScraper, agency_url, parse_neogov_jobs


def test_parse_neogov_jsonld_preferred():
    rows = parse_neogov_jobs(
        load_fixture("neogov_jobs.html"),
        default_department="City of Testville",
        city="Testville",
        county="King",
        page_url="https://www.governmentjobs.com/careers/testville",
    )
    titles = [r["position_title"] for r in rows]
    assert "Firefighter Recruit" in titles
    # Police Officer JSON-LD is filtered out.
    assert "Police Officer" not in titles
    # JSON-LD present -> anchor fallback ("Lateral Firefighter") not used.
    assert "Lateral Firefighter" not in titles

    ff = next(r for r in rows if r["position_title"] == "Firefighter Recruit")
    assert ff["source"] == "neogov"
    assert ff["role_type"] == "entry"
    assert ff["date_posted"] == date(2026, 6, 1)
    assert ff["application_deadline"] == date(2026, 8, 31)
    assert ff["city"] == "Testville"
    assert "/jobs/4567/" in ff["source_url"]


def test_parse_neogov_anchor_fallback():
    rows = parse_neogov_jobs(
        load_fixture("neogov_html_only.html"),
        default_department="City of Anchorton",
        city="Anchorton",
        county="Snohomish",
        page_url="https://www.governmentjobs.com/careers/anchorton",
    )
    titles = sorted(r["position_title"] for r in rows)
    assert titles == ["Firefighter / EMT", "Lateral Firefighter"]
    assert all(r["source_url"].startswith("https://www.governmentjobs.com") for r in rows)


def test_parse_neogov_spa_returns_empty():
    rows = parse_neogov_jobs(load_fixture("neogov_spa.html"), page_url="x")
    assert rows == []


def test_neogov_scrape_uses_configured_agencies(departments_yaml):
    class FakeNeogov(FakeGetMixin, NeogovScraper):
        departments_path = departments_yaml
        url_map = {agency_url("testville"): load_fixture("neogov_jobs.html")}

    rows = FakeNeogov(respect_robots=False, cache_ttl=0).scrape()
    # Only the agency with a neogov slug is fetched; JSON-LD firefighter kept.
    assert any(r["position_title"] == "Firefighter Recruit" for r in rows)
    assert all(r["source"] == "neogov" for r in rows)
