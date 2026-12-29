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
            return [Book(title=r["title"], author=r["author"], language=r["language"] or "am",
                         source=r["source"], url=r["url"], cover_image=r.get("cover_image") or None) for r in csv.DictReader(f)][:limit]
