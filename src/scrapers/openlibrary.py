import csv
import re
import time
import unicodedata
from typing import List

import requests

from .base_scraper import BaseScraper
from ..amharic_text import ETHIOPIC, lc_to_fidel
from ..models import Book

# Organisations catalogued as "authors" (ministries, conferences, library collections...)
CORPORATE = re.compile(
    r"collection|seminar|conference|committee|ministry|ministér|^ethiopia\.|^ʼItyop̣yā\.|\bcommission|"
    r"\binstitute|\buniversity|\bassociation|\bcouncil|\bagency|\bbureau|\bdept|\boffice\b|\bsociety\b|"
    r"\bchurch\b|\bmahbar|\bmāh̲bar|\bmaḥbar|\bdereǧet|\bkomišen|mātamiyā bét|\(|\)|"
    r"ማኅበ|ማህበ|ሚኒስቴር|ሚኒስትር|ኮሚሽን|ኮንፌዴሬሽን|ፌዴሬሽን|ድርጅት|ኮሚቴ|ዩኒቨርሲቲ|ማተሚያ ቤት|ጽሕፈት ቤት|መሥሪያ ቤት|ቤተ ክርስቲያን",
    re.I,
)
NOISE_SUBJECTS = re.compile(r"amharic|language materials|^fiction$", re.I)


class OpenLibraryScraper(BaseScraper):
    """Amharic-language works from Open Library's search API.

    Most records come from Library of Congress cataloguing, so titles/authors are in
    ALA-LC romanization; these are converted back to fidel and the original kept as
    ``*_romanized``. Records whose title can't be converted are skipped.

    Records tagged Ge'ez are only taken when listed in GEEZ_FILE: the tag is also on European
    editions, Bible printings, prayer leaflets and plain mistakes. The file holds the title,
    author and language as corrected by hand; everything else comes from the API.
    """

    GEEZ_FILE = "data/geez_openlibrary_books.csv"

    API_URL = "https://openlibrary.org/search.json"
    FIELDS = ("key,title,author_name,first_publish_year,publisher,isbn,"
              "number_of_pages_median,cover_i,subject,language")
    PAGE_SIZE = 1000
    MIN_PAGES = 40  # below this it's usually a government leaflet / pamphlet

    def __init__(self):
        self.headers = {"User-Agent": "ethiopian-book-scraper/1.0 (catalogue research)"}

    def _fetch_docs(self, limit: int, language: str = "amh") -> List[dict]:
        docs, page = [], 1
        while len(docs) < limit:
            print(f"[OpenLibrary] Fetching page {page}...")
            resp = requests.get(self.API_URL, headers=self.headers, timeout=180, params={
                "q": f"language:{language}", "fields": self.FIELDS, "limit": self.PAGE_SIZE, "page": page,
            })
            resp.raise_for_status()
            batch = resp.json().get("docs", [])
            if not batch:
                break
            docs.extend(batch)
            page += 1
            time.sleep(1)
        return docs

    def _add_details(self, book: Book, d: dict):
        pubs = [p for p in d.get("publisher") or [] if not re.search(r"sine nomine|not identified|addison-wesley|^\[", p, re.I)]
        if pubs:
            book.publisher = lc_to_fidel(pubs[0]) or pubs[0]
        isbns = sorted(d.get("isbn") or [], key=len, reverse=True)
        if isbns:
            book.isbn = isbns[0]
        if d.get("first_publish_year"):
            book.published_at = str(d["first_publish_year"])
        if d.get("number_of_pages_median"):
            book.page_count = d["number_of_pages_median"]
        if d.get("cover_i"):
            book.cover_image = f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg"
        book.category = [s for s in d.get("subject") or [] if not NOISE_SUBJECTS.search(s)][:3]

    def _to_book(self, d: dict):
        langs = d.get("language") or []
        title = unicodedata.normalize("NFC", d.get("title", ""))
        title = re.sub(r"\s+", " ", re.sub(r"\s*[=/:;]\s*$", "", title)).strip()
        # Only Amharic-only records (or ones already titled in fidel); multi-language
        # entries are mostly grammars, dictionaries and foreign editions.
        if not title or not (langs == ["amh"] or ETHIOPIC.search(title)):
            return None
        pages = d.get("number_of_pages_median")
        if pages and pages < self.MIN_PAGES:
            return None

        authors = [unicodedata.normalize("NFC", a).strip().rstrip(".") for a in d.get("author_name") or []]
        authors = [a for a in authors if a and a.lower() not in ("ethiopia", "unknown") and not CORPORATE.search(a)]
        if not authors:
            return None

        book = Book(title=title, source="OpenLibrary", url="https://openlibrary.org" + d["key"])
        if not ETHIOPIC.search(title):
            fidel_title = lc_to_fidel(title)
            if not fidel_title:
                return None
            book.title, book.title_romanized = fidel_title, title

        fidel_author = lc_to_fidel(authors[0])
        if fidel_author and CORPORATE.search(fidel_author):
            return None
        if fidel_author:
            book.author = fidel_author
        else:
            # Not LC romanization (e.g. "Võ Nguyên Giáp"): main.py transliterates Latin
            # names with `fidel`, which leaves accented letters behind, so fold to ASCII.
            # Names in other scripts (Cyrillic, ...) can't be transliterated at all.
            ascii_name = unicodedata.normalize("NFKD", authors[0]).encode("ascii", "ignore").decode()
            ascii_name = re.sub(r"\s+", " ", ascii_name).strip(" ,")
            if not re.search(r"[A-Za-z]{2}", ascii_name) or len(ascii_name) < len(authors[0]) * 0.8:
                return None
            book.author = ascii_name
        book.author_romanized = authors[0]

        self._add_details(book, d)
        return book

    def _geez_books(self) -> List[Book]:
        with open(self.GEEZ_FILE, newline="", encoding="utf-8") as f:
            listed = {row["key"]: row for row in csv.DictReader(f)}
        books = []
        for d in self._fetch_docs(limit=10_000, language="gez"):
            row = listed.pop(d["key"].rsplit("/", 1)[-1], None)
            if not row:
                continue
            book = Book(title=row["title"], author=row["author"], language=row["language"],
                        source="OpenLibrary", url="https://openlibrary.org" + d["key"])
            self._add_details(book, d)
            books.append(book)
        if listed:
            print(f"[OpenLibrary] Not found any more: {', '.join(listed)}")
        return books

    def scrape(self, limit: int = 100) -> List[Book]:
        books, seen = [], set()
        for d in self._fetch_docs(limit=10_000):
            if len(books) >= limit:
                break
            if d["key"] in seen:
                continue
            seen.add(d["key"])
            book = self._to_book(d)
            if book:
                books.append(book)
        geez = self._geez_books()
        print(f"[OpenLibrary] {len(books)} usable Amharic records, {len(geez)} Ge'ez.")
        return (geez + books)[:limit]  # Ge'ez first: some are also tagged Amharic
