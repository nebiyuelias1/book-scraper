import csv
from typing import List

from .base_scraper import BaseScraper
from ..models import Book


class GeezFrontierScraper(BaseScraper):
    """Books in the Ge'ez Frontier Foundation's archive (github.com/geezorg/ebooks).

    The archive has no catalogue: file names are ad-hoc Latin spellings. The titles, authors
    and years in DATA_FILE were read off the books' title pages. Bible files, grammars in
    English and books without a named author are left out. Rows carry no url because the
    archive holds full texts, some with a copyright notice on the title page.
    """

    DATA_FILE = "data/geez_frontier_books.csv"

    def scrape(self, limit: int = 100) -> List[Book]:
        with open(self.DATA_FILE, newline="", encoding="utf-8") as f:
            return [
                Book(title=r["title"], author=r["author"], published_at=r["published_at"] or None,
                     language=r["language"], category=[r["category"]], source="GeezFrontier")
                for r in csv.DictReader(f)
            ][:limit]
