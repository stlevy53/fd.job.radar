"""Tests for department-name canonicalization and cross-source dedupe."""

from __future__ import annotations

from datetime import date

import pytest

from radar.normalize import canonicalize_department_name, normalize_and_dedupe


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("kirkland fire dept", "Kirkland Fire Department"),
        ("Kirkland Fire Dept.", "Kirkland Fire Department"),
        ("Clark County FD #3", "Clark County Fire District 3"),
        ("Clark County Fire District 3", "Clark County Fire District 3"),
        ("Clark County FD3", "Clark County Fire District 3"),
        ("Snohomish County Fire District No. 3", "Snohomish County Fire District 3"),
        ("Renton   RFA", "Renton Regional Fire Authority"),
        ("central pierce fire & rescue", "Central Pierce Fire & Rescue"),
        ("Central Pierce Fire and Rescue", "Central Pierce Fire & Rescue"),
        ("  Puget  Sound  Regional  Fire  Authority ", "Puget Sound Regional Fire Authority"),
    ],
)
def test_canonicalize_department_name(raw, expected):
    assert canonicalize_department_name(raw) == expected


def test_canonicalize_variants_collapse_equal():
    a = canonicalize_department_name("Clark County Fire District #3")
    b = canonicalize_department_name("Clark County FD 3")
    assert a == b == "Clark County Fire District 3"


def _pst():
    return {
        "source": "public_safety_testing",
        "source_url": "https://pst/kirkland",
        "department_name": "Kirkland Fire Dept",
        "position_title": "Firefighter",
        "city": "Kirkland",
        "county": None,
        "state": "WA",
        "role_type": "entry",
        "vacancies": 2,
        "status": "open",
        "date_posted": date(2026, 5, 1),
        "application_deadline": None,
        "testing_deadline": date(2026, 8, 14),
        "raw_json": None,
    }


def _ntn():
    return {
        "source": "national_testing_network",
        "source_url": "https://ntn/kirkland",
        "department_name": "Kirkland Fire Department",
        "position_title": "Firefighter/Paramedic",
        "city": None,
        "county": "King",
        "state": "WA",
        "role_type": "entry",
        "vacancies": None,
        "status": "continuous",
        "date_posted": None,
        "application_deadline": date(2026, 9, 30),
        "testing_deadline": None,
        "raw_json": None,
    }


def test_dedupe_collapses_cross_source_duplicate():
    result = normalize_and_dedupe([_ntn(), _pst()])
    assert len(result) == 1
    kept = result[0]
    # PST wins on priority; its source_url is preserved.
    assert kept["source"] == "public_safety_testing"
    assert kept["source_url"] == "https://pst/kirkland"
    # Missing fields back-filled from the NTN duplicate.
    assert kept["county"] == "King"
    assert kept["application_deadline"] == date(2026, 9, 30)
    # PST-provided fields are retained.
    assert kept["vacancies"] == 2
    assert kept["testing_deadline"] == date(2026, 8, 14)
    assert kept["city"] == "Kirkland"


def test_dedupe_keeps_department_name_canonical():
    result = normalize_and_dedupe([_pst(), _ntn()])
    assert result[0]["department_name"] == "Kirkland Fire Department"


def test_different_role_type_not_merged():
    pst = _pst()
    lateral = _ntn()
    lateral["role_type"] = "lateral"
    lateral["position_title"] = "Lateral Firefighter"
    result = normalize_and_dedupe([pst, lateral])
    assert len(result) == 2


def test_different_department_not_merged():
    pst = _pst()
    other = _ntn()
    other["department_name"] = "Seattle Fire Department"
    result = normalize_and_dedupe([pst, other])
    assert len(result) == 2


def test_priority_order_neogov_over_department_site():
    neo = _pst()
    neo["source"] = "neogov"
    neo["source_url"] = "https://neogov/x"
    neo["county"] = None
    dept = _pst()
    dept["source"] = "department_site"
    dept["source_url"] = "https://dept/x"
    dept["county"] = "Pierce"
    result = normalize_and_dedupe([dept, neo])
    assert len(result) == 1
    assert result[0]["source"] == "neogov"
    assert result[0]["county"] == "Pierce"  # back-filled from department_site


def test_schema_keys_unchanged():
    original = _pst()
    keys_before = set(original.keys())
    result = normalize_and_dedupe([original])
    assert set(result[0].keys()) == keys_before
