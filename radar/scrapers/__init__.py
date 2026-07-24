"""Scrapers package.

Concrete scrapers subclass :class:`radar.scrapers.base.BaseScraper` and
register themselves with the ``@register_scraper`` decorator so the pipeline
can discover and instantiate them.

Importing this package imports every concrete scraper module so their
``@register_scraper`` decorators run and the registry is populated.
"""

from radar.scrapers import (  # noqa: F401  (import side effect: registration)
    department_site,
    national_testing_network,
    neogov,
    public_safety_testing,
)

__all__ = [
    "public_safety_testing",
    "national_testing_network",
    "neogov",
    "department_site",
]
