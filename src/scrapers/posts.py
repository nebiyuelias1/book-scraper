import csv
import os
from typing import List

from .base_scraper import BaseScraper
from ..models import Book


class PostBooksScraper(BaseScraper):
    """Books read off new-book posts (bookstore Telegram channels, BookTok captions).

    The rows in DATA_FILE are added with `python -m src.posts`, which keeps a book only when
    its post gives both the title and the author. Each row links to its post.
    """

    DATA_FILE = "data/post_books.csv"

    def scrape(self, limit: int = 100) -> List[Book]:
        if not os.path.exists(self.DATA_FILE):
            return []
        with open(self.DATA_FILE, newline="", encoding="utf-8") as f:
            return [self._book(r) for r in csv.DictReader(f)][:limit]

    @staticmethod
    def _book(r: dict) -> Book:
        get = lambda k: (r.get(k) or "").strip() or None
        pages = get("page_count")
        return Book(title=r["title"], author=r["author"], language=get("language") or "am",
                    title_en=get("title_en"), description=get("description"), publisher=get("publisher"),
                    published_at=get("published_at"), page_count=int(pages) if pages else None,
                    isbn=get("isbn"), category=[c for c in (get("category") or "").split("|") if c],
                    source=r["source"], url=r["url"], cover_image=get("cover_image"))
