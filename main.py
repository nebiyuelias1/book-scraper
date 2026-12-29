import argparse
import csv
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, List

from abyssinica import romanization
from fidel import Transliterate

from src.amharic_text import DuplicateIndex
from src.enrichment import GoogleBooksEnricher
from src.models import Book
from src.scrapers.booksiteethiopia import BookSiteEthiopiaScraper
from src.scrapers.ethiobookreview import EthioBookReviewScraper
from src.scrapers.gebeyaaddis import GebeyaAddisScraper
from src.scrapers.geezfrontier import GeezFrontierScraper
from src.scrapers.goodreads import GoodreadsScraper
from src.scrapers.hahubooks import HahuBooksScraper
from src.scrapers.mereb import MerebScraper
from src.scrapers.openlibrary import OpenLibraryScraper
from src.scrapers.soderestore import SodereStoreScraper
from src.scrapers.telegram import TelegramScraper
from src.scrapers.posts import PostBooksScraper

OUTPUT_FILENAME = "data/ethiopian_books.csv"
# Duplicates confirmed by hand that DuplicateIndex can't tell are the same book
# (columns: title, author, duplicate_of). Never added, so --append doesn't bring them back.
KNOWN_DUPLICATES_FILENAME = "data/known_duplicates.csv"
FIELDNAMES = [
    "title",
    "title_en",
    "title_romanized",
    "author",
    "author_romanized",
    "description",
    "published_at",
    "language",
    "page_count",
    "cover_image",
    "publisher",
    "isbn",
    "source",
    "url",
    "category",
]


def save_books_to_csv(books: List[Book], filename: str, existing_rows: List[dict] = ()):
    with open(filename, "w", newline="", encoding="utf-8") as output_file:
        dict_writer = csv.DictWriter(
            output_file, fieldnames=FIELDNAMES, extrasaction="ignore"
        )
        dict_writer.writeheader()
        for row in existing_rows:
            dict_writer.writerow(row)
        for book in books:
            dict_writer.writerow(book.to_dict())


def load_existing_rows(filename: str) -> List[dict]:
    if not os.path.exists(filename):
        return []
    with open(filename, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    parser = argparse.ArgumentParser(description="Scrape Ethiopian/Amharic book metadata.")
    parser.add_argument(
        "--sources",
        help="Comma-separated sources to run (default: all). "
        "Options: mereb, ethiobookreview, goodreads, hahubooks, gebeyaaddis, "
        "soderestore, openlibrary, booksite, geezfrontier, posts, telegram",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help=f"Keep the rows already in {OUTPUT_FILENAME} and only add books not in it.",
    )
    parser.add_argument(
        "--no-enrich", action="store_true", help="Skip Google Books enrichment."
    )
    args = parser.parse_args()

    LIMIT_PER_SOURCE = 5000
    EXCLUDE_AUTHORS = [
        # r"Abiy\s*Ahmed",
        # r"አብይ\s*አህመድ"
    ]

    exclude_pattern = re.compile("|".join(EXCLUDE_AUTHORS), re.IGNORECASE)

    all_books: List[Book] = []
    seen_titles = set()
    # Catches the same book under a spelling variant, with or without its subtitle, or with
    # the author spelled differently by another source.
    seen_books = DuplicateIndex()
    known_duplicates = {
        (row["title"], row["author"]) for row in load_existing_rows(KNOWN_DUPLICATES_FILENAME)
    }

    def remember(title: str, author: str):
        seen_titles.add(" ".join(title.strip().lower().split()))
        seen_books.add(title, author)

    existing_rows = load_existing_rows(OUTPUT_FILENAME) if args.append else []
    for row in existing_rows:
        remember(row["title"], row["author"])
    if existing_rows:
        print(f"Appending to {len(existing_rows)} existing books in {OUTPUT_FILENAME}.")

    def add_books_if_unique(new_books: List[Book]):
        count = 0
        for book in new_books:
            if not book.title:
                continue

            if EXCLUDE_AUTHORS and book.author and exclude_pattern.search(book.author):
                print(f"Skipping book by excluded author: {book.author} - {book.title}")
                continue

            # Ensure Author is in Amharic if it's currently in English
            if book.author and not re.search(r"[ሀ-፿]", book.author):
                try:
                    # If it has no Ethiopic characters, assume it's English/Latin and convert
                    book.author_romanized = (
                        book.author_romanized or book.author
                    )  # Save original English as romanized
                    # Lowercase is required for fidel to handle capitalization correctly
                    book.author = Transliterate(book.author.lower()).transliterate()
                except Exception as e:
                    print(
                        f"Warning: Failed to transliterate author '{book.author}': {e}"
                    )

            # Romanize if not already present
            if not book.title_romanized and book.title:
                try:
                    book.title_romanized = romanization.romanize(book.title)
                except Exception:
                    book.title_romanized = None

            if not book.author_romanized and book.author:
                try:
                    book.author_romanized = romanization.romanize(book.author)
                except Exception:
                    book.author_romanized = None

            norm_title = " ".join(book.title.strip().lower().split())
            if norm_title in seen_titles:
                continue
            if (book.title, book.author) in known_duplicates:
                continue
            if seen_books.find(book.title, book.author):
                continue
            remember(book.title, book.author)
            all_books.append(book)
            count += 1
        return count

    def known_authors() -> List[str]:
        return [r["author"] for r in existing_rows] + [b.author for b in all_books]

    sources: List[tuple[str, str, Callable[[], object]]] = [
        ("mereb", "Mereb", MerebScraper),
        ("ethiobookreview", "EthioBookReview", EthioBookReviewScraper),
        ("goodreads", "Goodreads", GoodreadsScraper),
        ("hahubooks", "HahuBooks", HahuBooksScraper),
        ("gebeyaaddis", "GebeyaAddis", GebeyaAddisScraper),
        ("soderestore", "SodereStore", SodereStoreScraper),
        ("openlibrary", "OpenLibrary", OpenLibraryScraper),
        ("booksite", "BookSiteEthiopia", BookSiteEthiopiaScraper),
        ("geezfrontier", "GeezFrontier", GeezFrontierScraper),
        # Books read off new-book posts with `python -m src.posts` (see its docstring).
        ("posts", "Posts", PostBooksScraper),
        # Telegram runs last: it validates author names against everything collected so far.
        ("telegram", "Telegram", lambda: TelegramScraper(known_authors=known_authors())),
    ]
    selected = {s.strip() for s in args.sources.split(",")} if args.sources else None
    if selected:
        unknown = selected - {key for key, _, _ in sources}
        if unknown:
            parser.error(f"Unknown source(s): {', '.join(sorted(unknown))}")

    failed = []
    for step, (key, name, make_scraper) in enumerate(sources, 1):
        if selected and key not in selected:
            continue
        try:
            print(f"\n{step}. Starting {name} Scraper...")
            books = make_scraper().scrape(limit=LIMIT_PER_SOURCE)
            added = add_books_if_unique(books)
            print(f"Finished {name}. Collected {len(books)} books. Added {added} unique.")
        except Exception as e:
            print(f"{name} Scraper failed: {e}")
            failed.append(name)

    # Enrich Data with Google Books API
    if all_books and not args.no_enrich:
        print("\nStarting Google Books Enrichment...")
        enricher = GoogleBooksEnricher()

        # Filter books that need enrichment to avoid wasting threads
        books_to_enrich = [
            b for b in all_books if not (b.isbn and b.page_count and b.publisher)
        ]

        total_to_enrich = len(books_to_enrich)
        print(
            f"Identifying books to enrich: {total_to_enrich} out of {len(all_books)} need data."
        )

        if books_to_enrich:
            # max_workers=5 is a safe starting point to avoid 429s too quickly
            with ThreadPoolExecutor(max_workers=5) as executor:
                # Submit all tasks
                future_to_book = {
                    executor.submit(enricher.enrich, book): book
                    for book in books_to_enrich
                }

                completed = 0
                for future in as_completed(future_to_book):
                    completed += 1
                    # Print progress (overwrite line)
                    print(
                        f"Enriching progress: {completed}/{total_to_enrich}...",
                        end="\r",
                    )

            print(f"\nFinished processing {total_to_enrich} books.")
        else:
            print("No books needed enrichment.")

    # Save Combined Results
    if all_books or existing_rows:
        save_books_to_csv(all_books, OUTPUT_FILENAME, existing_rows)
        print(
            f"\nSUCCESS: Saved {len(existing_rows) + len(all_books)} books "
            f"({len(all_books)} new) to {OUTPUT_FILENAME}"
        )
    else:
        print("\nNo books collected from any source.")
    if failed:
        sys.exit(f"Failed: {', '.join(failed)}")  # non-zero exit, so a scheduled run shows the failure


if __name__ == "__main__":
    main()
