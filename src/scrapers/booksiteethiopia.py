import json
import re
import time
from typing import List, Optional

import requests
from bs4 import BeautifulSoup

from .base_scraper import BaseScraper
from ..amharic_text import ETHIOPIC
from ..models import Book

TRANSLATOR_PREFIX = re.compile(r"^(?:ትርጉም|ተርጉም|ትርጉምና ዝግጅት|ትርጉም እና ዝግጅት|ተርጓሚ)\s*[-:፦]?\s*(?:በ(?=\S))?(.+)$")


class BookSiteEthiopiaScraper(BaseScraper):
    """WooCommerce store; the 'Amharic Books' category. The REST API is blocked by
    mod_security, so this walks the HTML category pages and each product page."""

    CATEGORY_URL = "https://www.booksiteethiopia.com/product-category/amharic-books/"

    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
            "Accept": "text/html",
        }

    def _get(self, url: str) -> Optional[str]:
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=self.headers, timeout=40)
                if resp.status_code == 200:
                    return resp.text
                print(f"[BookSite] {resp.status_code} for {url}")
                return None
            except requests.RequestException as e:
                print(f"[BookSite] retry {attempt + 1} for {url}: {e}")
                time.sleep(5 * (attempt + 1))
        return None

    def _product_links(self) -> List[str]:
        links, page = [], 1
        while True:
            print(f"[BookSite] Listing page {page}...")
            html = self._get(self.CATEGORY_URL + (f"?product-page={page}" if page > 1 else ""))
            if not html:
                break
            found = re.findall(r'href="(https://www\.booksiteethiopia\.com/product/[^"]+)"', html)
            new = [u for u in dict.fromkeys(found) if u not in links]
            if not new:
                break
            links.extend(new)
            page += 1
            time.sleep(1)
        return links

    def _parse_product(self, url: str, html: str) -> Optional[Book]:
        soup = BeautifulSoup(html, "html.parser")
        product = {}
        for tag in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(tag.string or "")
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("@type") == "Product":
                product = data
        title = re.sub(r"\s+", " ", product.get("name", "")).strip()
        if not title or not ETHIOPIC.search(title):
            return None

        m = re.search(r"Author:\s*([^\n]+)", soup.get_text("\n"))
        author = m.group(1).strip() if m else ""
        tm = TRANSLATOR_PREFIX.match(author)
        if tm:  # translated works are listed under the translator
            author = tm.group(1).strip()
        if not author or author.lower() in ("unknown", "n/a", "-"):
            return None

        desc_div = soup.find(id="tab-description")
        description = re.sub(r"\s+", " ", desc_div.get_text(" ")).strip() if desc_div else None
        description = re.sub(r"^Description\s*", "", description or "") or None
        return Book(title=title, author=author, description=description,
                    cover_image=product.get("image"), source="BookSiteEthiopia", url=url)

    def scrape(self, limit: int = 100) -> List[Book]:
        books = []
        for url in self._product_links():
            if len(books) >= limit:
                break
            html = self._get(url)
            book = self._parse_product(url, html) if html else None
            if book:
                books.append(book)
            time.sleep(0.7)
        print(f"[BookSite] {len(books)} books.")
        return books
