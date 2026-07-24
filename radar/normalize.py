"""Department-name canonicalization + cross-source dedupe.

Two public functions the pipeline/app layer builds against:

* :func:`canonicalize_department_name` — turn the many ways a department writes
  its own name into one canonical spelling (expand ``Dept``/``FD``/``FPD``/
  ``RFA`` abbreviations, unify ``Fire District #3`` / ``Fire District 3`` /
  ``FD3``, collapse whitespace, consistent casing).
* :func:`normalize_and_dedupe` — canonicalize every opening's department name in
  place, then collapse cross-source duplicates (same canonical department + same
  role type + similar title) into a single record, keeping the highest-priority
  source and back-filling missing fields from the duplicates.

Dependency-light: stdlib :mod:`re` + :mod:`difflib` only.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Optional

__all__ = ["canonicalize_department_name", "normalize_and_dedupe"]


# --------------------------------------------------------------------------- #
# Department-name canonicalization
# --------------------------------------------------------------------------- #
#: Words kept lower-case in the middle of a name.
_LOWER_WORDS = {"of", "and", "the", "at"}

#: Tokens that should stay upper-case after title-casing.
_ACRONYMS = {"EMS", "EMT", "RFA", "FPD"}


def canonicalize_department_name(name: str) -> str:
    """Return a canonical spelling of a fire-department name.

    Examples::

        "kirkland fire dept"        -> "Kirkland Fire Department"
        "Clark County FD #3"        -> "Clark County Fire District 3"
        "Renton  RFA"               -> "Renton Regional Fire Authority"
        "central pierce fire & rescue" -> "Central Pierce Fire & Rescue"
    """

    if not name:
        return ""

    text = re.sub(r"\s+", " ", str(name)).strip()
    text = text.replace("\xa0", " ")

    # Normalize the "and"/"&" join to "&" for consistency.
    text = re.sub(r"\s+&\s+", " & ", text)
    text = re.sub(r"\s+and\s+", " & ", text, flags=re.IGNORECASE)

    # Drop "#" and "No." before district numbers: "#3" / "No. 3" -> "3".
    text = re.sub(r"#\s*(\d+)", r"\1", text)
    text = re.sub(r"\bNo\.?\s*(\d+)", r"\1", text, flags=re.IGNORECASE)

    # Expand "FD3" / "FD 3" -> "Fire District 3" (only when a number follows).
    text = re.sub(r"\bFD\s*(\d+)\b", r"Fire District \1", text, flags=re.IGNORECASE)

    # Common abbreviation expansions (word-boundary, case-insensitive).
    expansions = (
        (r"\bFire\s+Dept\.?\b", "Fire Department"),
        (r"\bDept\.?\b", "Department"),
        (r"\bDist\.?\b", "District"),
        (r"\bFire\s+Prot\.?\s+Dist\.?\b", "Fire Protection District"),
        (r"\bFPD\b", "Fire Protection District"),
        (r"\bRFA\b", "Regional Fire Authority"),
        (r"\bCo\.?\s+Fire\b", "County Fire"),
    )
    for pattern, repl in expansions:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return _smart_titlecase(text)


def _smart_titlecase(text: str) -> str:
    words = text.split(" ")
    out: list[str] = []
    for i, word in enumerate(words):
        out.append(_titlecase_word(word, first=i == 0))
    return " ".join(out)


def _titlecase_word(word: str, first: bool) -> str:
    if not word:
        return word
    if word == "&":
        return word
    upper = word.upper()
    if upper in _ACRONYMS:
        return upper
    stripped = word.strip(".,")
    if not first and stripped.lower() in _LOWER_WORDS:
        return stripped.lower()
    # Pure number stays as-is.
    if word.isdigit():
        return word
    # Handle hyphenated / slashed tokens piecewise.
    for sep in ("-", "/"):
        if sep in word:
            return sep.join(_titlecase_word(part, first=False) for part in word.split(sep))
    return word[:1].upper() + word[1:].lower()


# --------------------------------------------------------------------------- #
# Cross-source dedupe
# --------------------------------------------------------------------------- #
#: Kept record wins by source priority (lower index == higher priority).
_SOURCE_PRIORITY = (
    "public_safety_testing",
    "national_testing_network",
    "neogov",
    "department_site",
)

#: Similarity threshold for two titles (same dept + role) to be "the same".
_TITLE_RATIO = 0.82

#: Scalar fields back-filled onto the kept record from lower-priority dupes.
_FILL_FIELDS = (
    "city",
    "county",
    "state",
    "vacancies",
    "date_posted",
    "application_deadline",
    "testing_deadline",
)


def _priority(source: Optional[str]) -> int:
    try:
        return _SOURCE_PRIORITY.index(source or "")
    except ValueError:
        return len(_SOURCE_PRIORITY)  # unknown sources rank last


def _norm_title(title: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def _titles_match(a: str, b: str) -> bool:
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return na == nb
    if na == nb or na in nb or nb in na:
        return True
    return SequenceMatcher(None, na, nb).ratio() >= _TITLE_RATIO


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def normalize_and_dedupe(openings: list[dict]) -> list[dict]:
    """Canonicalize department names and collapse cross-source duplicates.

    Input is the concatenation of every scraper's output dicts. For each dict
    the ``department_name`` is canonicalized in place. Duplicates — same
    canonical department + same ``role_type`` + a similar ``position_title`` —
    are collapsed to a single record: the highest-priority source
    (PST > NTN > NEOGOV > department_site) is kept, its ``source_url`` is
    preserved, and any missing scalar fields (deadlines, vacancies, city,
    county, ...) are back-filled from the lower-priority duplicates.

    The dict schema/keys are never changed.
    """

    # 1) Canonicalize in place.
    for opening in openings:
        if "department_name" in opening:
            opening["department_name"] = canonicalize_department_name(opening.get("department_name", ""))

    # 2) Cluster by (canonical dept, role_type) + fuzzy title.
    clusters: list[list[dict]] = []
    index: dict[tuple[str, str], list[list[dict]]] = {}

    for opening in openings:
        dept = (opening.get("department_name") or "").lower()
        role = (opening.get("role_type") or "").lower()
        title = opening.get("position_title") or ""
        bucket = index.setdefault((dept, role), [])

        placed = False
        for cluster in bucket:
            if _titles_match(cluster[0].get("position_title") or "", title):
                cluster.append(opening)
                placed = True
                break
        if not placed:
            cluster = [opening]
            bucket.append(cluster)
            clusters.append(cluster)

    # 3) Collapse each cluster to one merged record.
    result: list[dict] = []
    for cluster in clusters:
        result.append(_merge_cluster(cluster))
    return result


def _merge_cluster(cluster: list[dict]) -> dict:
    if len(cluster) == 1:
        return cluster[0]

    ordered = sorted(cluster, key=lambda o: _priority(o.get("source")))
    kept = ordered[0]

    for dup in ordered[1:]:
        for field in _FILL_FIELDS:
            if _is_empty(kept.get(field)) and not _is_empty(dup.get(field)):
                kept[field] = dup[field]
    return kept
