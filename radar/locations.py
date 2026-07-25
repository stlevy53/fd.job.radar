"""Washington city -> county derivation for dashboard filtering.

Some sources (National Testing Network, Public Safety Testing) give us a city
but leave ``county`` empty, so a county filter built only from stored values
silently omits counties that really have openings (e.g. Snohomish, Whatcom).
This module backfills the county from the city so *every* county actually
represented shows up as a filter option and its rows are filterable.

Deliberately dependency-light (stdlib only) and easy to extend: add a
``"city": "County"`` entry to :data:`WA_CITY_COUNTY` when a new city appears in
the scraped data. County names are stored *bare* (no ``" County"`` suffix);
:func:`canonical_county` adds the suffix so display/filtering are consistent.
"""

from __future__ import annotations

from typing import Optional

__all__ = ["WA_CITY_COUNTY", "canonical_county", "county_for_city", "derive_county"]


#: Bare WA county name for a given (lower-cased) city. Seeded with every city
#: present in the scraped data plus common WA cities; extend as needed.
WA_CITY_COUNTY: dict[str, str] = {
    # King
    "seattle": "King",
    "bellevue": "King",
    "kirkland": "King",
    "renton": "King",
    "kent": "King",
    "auburn": "King",
    "burien": "King",
    "federal way": "King",
    "redmond": "King",
    "bothell": "King",
    "shoreline": "King",
    "sammamish": "King",
    "issaquah": "King",
    "kenmore": "King",
    "enumclaw": "King",
    "des moines": "King",
    "seatac": "King",
    "tukwila": "King",
    "woodinville": "King",
    "maple valley": "King",
    "covington": "King",
    "north bend": "King",
    "snoqualmie": "King",
    "port of seattle": "King",
    # Snohomish
    "everett": "Snohomish",
    "lynnwood": "Snohomish",
    "marysville": "Snohomish",
    "edmonds": "Snohomish",
    "lake stevens": "Snohomish",
    "mukilteo": "Snohomish",
    "mill creek": "Snohomish",
    "monroe": "Snohomish",
    "snohomish": "Snohomish",
    "arlington": "Snohomish",
    "stanwood": "Snohomish",
    "granite falls": "Snohomish",
    "gold bar": "Snohomish",
    "sultan": "Snohomish",
    "getchell": "Snohomish",
    "mountlake terrace": "Snohomish",
    "brier": "Snohomish",
    "darrington": "Snohomish",
    # Pierce
    "tacoma": "Pierce",
    "puyallup": "Pierce",
    "lakewood": "Pierce",
    "bonney lake": "Pierce",
    "university place": "Pierce",
    "sumner": "Pierce",
    "gig harbor": "Pierce",
    "fife": "Pierce",
    "edgewood": "Pierce",
    "buckley": "Pierce",
    "orting": "Pierce",
    "eatonville": "Pierce",
    "graham": "Pierce",
    "spanaway": "Pierce",
    "parkland": "Pierce",
    "dupont": "Pierce",
    "steilacoom": "Pierce",
    # Clark
    "vancouver": "Clark",
    "ridgefield": "Clark",
    "brush prairie": "Clark",
    "battle ground": "Clark",
    "camas": "Clark",
    "washougal": "Clark",
    "la center": "Clark",
    "hazel dell": "Clark",
    # Whatcom
    "bellingham": "Whatcom",
    "lynden": "Whatcom",
    "ferndale": "Whatcom",
    "blaine": "Whatcom",
    "everson": "Whatcom",
    "nooksack": "Whatcom",
    "sumas": "Whatcom",
    # Skagit
    "mount vernon": "Skagit",
    "burlington": "Skagit",
    "sedro-woolley": "Skagit",
    "anacortes": "Skagit",
    "concrete": "Skagit",
    "la conner": "Skagit",
    # Thurston
    "olympia": "Thurston",
    "lacey": "Thurston",
    "tumwater": "Thurston",
    "yelm": "Thurston",
    "tenino": "Thurston",
    "rainier": "Thurston",
    "east olympia": "Thurston",
    "rochester": "Thurston",
    # Spokane
    "spokane": "Spokane",
    "spokane valley": "Spokane",
    "cheney": "Spokane",
    "liberty lake": "Spokane",
    "deer park": "Spokane",
    "medical lake": "Spokane",
    "valleyford": "Spokane",
    "airway heights": "Spokane",
    # Benton
    "kennewick": "Benton",
    "richland": "Benton",
    "west richland": "Benton",
    "prosser": "Benton",
    "benton city": "Benton",
    # Franklin
    "pasco": "Franklin",
    "connell": "Franklin",
    # Yakima
    "yakima": "Yakima",
    "sunnyside": "Yakima",
    "toppenish": "Yakima",
    "selah": "Yakima",
    "grandview": "Yakima",
    "union gap": "Yakima",
    "wapato": "Yakima",
    "zillah": "Yakima",
    # Cowlitz
    "longview": "Cowlitz",
    "kelso": "Cowlitz",
    "castle rock": "Cowlitz",
    "kalama": "Cowlitz",
    "woodland": "Cowlitz",
    # Grays Harbor
    "aberdeen": "Grays Harbor",
    "hoquiam": "Grays Harbor",
    "ocean shores": "Grays Harbor",
    "montesano": "Grays Harbor",
    "elma": "Grays Harbor",
    "westport": "Grays Harbor",
    "cosmopolis": "Grays Harbor",
    # Lewis
    "chehalis": "Lewis",
    "centralia": "Lewis",
    "napavine": "Lewis",
    "morton": "Lewis",
    "winlock": "Lewis",
    # Kitsap
    "bremerton": "Kitsap",
    "silverdale": "Kitsap",
    "port orchard": "Kitsap",
    "poulsbo": "Kitsap",
    "bainbridge island": "Kitsap",
    "kingston": "Kitsap",
    # Clallam
    "port angeles": "Clallam",
    "sequim": "Clallam",
    "forks": "Clallam",
    # Jefferson
    "port townsend": "Jefferson",
    "port hadlock": "Jefferson",
    # Island
    "oak harbor": "Island",
    "coupeville": "Island",
    "langley": "Island",
    "camano island": "Island",
    "whidbey island": "Island",
    "freeland": "Island",
    "clinton": "Island",
    # Kittitas
    "ellensburg": "Kittitas",
    "cle elum": "Kittitas",
    "kittitas": "Kittitas",
    # Grant
    "moses lake": "Grant",
    "ephrata": "Grant",
    "quincy": "Grant",
    "mattawa": "Grant",
    "warden": "Grant",
    "soap lake": "Grant",
    # Whitman
    "pullman": "Whitman",
    "colfax": "Whitman",
    "palouse": "Whitman",
    # Walla Walla
    "walla walla": "Walla Walla",
    "college place": "Walla Walla",
    "waitsburg": "Walla Walla",
    # Pacific
    "ocean park": "Pacific",
    "long beach": "Pacific",
    "raymond": "Pacific",
    "south bend": "Pacific",
    "ilwaco": "Pacific",
    # Chelan
    "wenatchee": "Chelan",
    "chelan": "Chelan",
    "leavenworth": "Chelan",
    "cashmere": "Chelan",
    # Douglas
    "east wenatchee": "Douglas",
    "bridgeport": "Douglas",
    # Mason
    "shelton": "Mason",
    "belfair": "Mason",
    # Okanogan
    "omak": "Okanogan",
    "okanogan": "Okanogan",
    "brewster": "Okanogan",
    # Stevens
    "colville": "Stevens",
    "chewelah": "Stevens",
    # Adams
    "othello": "Adams",
    "ritzville": "Adams",
    # Asotin
    "clarkston": "Asotin",
    "asotin": "Asotin",
    # Klickitat
    "goldendale": "Klickitat",
    "white salmon": "Klickitat",
    # San Juan
    "friday harbor": "San Juan",
    # Skamania
    "stevenson": "Skamania",
    # Wahkiakum
    "cathlamet": "Wahkiakum",
}


def _key(city: Optional[str]) -> str:
    """Normalize a city name to a lookup key (lower-cased, single-spaced)."""

    return " ".join((city or "").strip().lower().split())


def canonical_county(name: Optional[str]) -> Optional[str]:
    """Return a county in the canonical ``"<Name> County"`` form, or ``None``.

    Idempotent: both ``"King"`` and ``"King County"`` -> ``"King County"``. This
    keeps the dropdown option, the row's ``data-county`` attribute, and the
    combined Location column all agreeing on one spelling.
    """

    n = " ".join((name or "").strip().split())
    if not n:
        return None
    if n.lower().endswith("county"):
        n = n[: -len("county")].strip()
    return f"{n} County" if n else None


def county_for_city(city: Optional[str]) -> Optional[str]:
    """Return the bare county for a WA ``city`` via :data:`WA_CITY_COUNTY`."""

    return WA_CITY_COUNTY.get(_key(city))


def derive_county(city: Optional[str], county: Optional[str] = None) -> Optional[str]:
    """Return the canonical county for a row, deriving from ``city`` if needed.

    Prefers an explicitly-provided ``county`` (canonicalized); otherwise looks
    the ``city`` up in :data:`WA_CITY_COUNTY`. Returns ``None`` when neither
    yields a county.
    """

    if county and county.strip():
        return canonical_county(county)
    return canonical_county(county_for_city(city))
