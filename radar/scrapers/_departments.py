"""Load the seed department list (``config/departments.yaml``).

Small shared helper used by the NEOGOV and per-department scrapers. Kept
dependency-light (PyYAML only) and defensive: a missing/broken file yields an
empty list rather than raising.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger(__name__)

#: repo_root/config/departments.yaml (this file is radar/scrapers/_departments.py)
DEFAULT_DEPARTMENTS_PATH = Path(__file__).resolve().parents[2] / "config" / "departments.yaml"


def load_departments(path: Optional[Path | str] = None) -> list[dict[str, Any]]:
    """Return the list of department dicts from ``departments.yaml``.

    Each dict has at least ``name``; commonly ``city``, ``county``,
    ``career_url``, and an ``aggregators`` sub-dict (``pst_slug``,
    ``neogov_agency``, ``ntn_agency``).
    """

    p = Path(path) if path else DEFAULT_DEPARTMENTS_PATH
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("departments: cannot read %s: %s", p, exc)
        return []
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        logger.warning("departments: invalid YAML in %s: %s", p, exc)
        return []
    departments = data.get("departments") if isinstance(data, dict) else None
    if not isinstance(departments, list):
        return []
    return [d for d in departments if isinstance(d, dict) and d.get("name")]


def neogov_slug(dept: dict[str, Any]) -> Optional[str]:
    """Return the NEOGOV/GovernmentJobs agency slug for a department, if any."""

    agg = dept.get("aggregators") or {}
    if isinstance(agg, dict):
        slug = agg.get("neogov_agency")
        if slug:
            return str(slug).strip()
    # Fall back to a governmentjobs.com career_url slug.
    url = dept.get("career_url") or ""
    if "governmentjobs.com/careers/" in url:
        tail = url.split("governmentjobs.com/careers/", 1)[1]
        slug = tail.split("/")[0].split("?")[0].strip()
        return slug or None
    return None
