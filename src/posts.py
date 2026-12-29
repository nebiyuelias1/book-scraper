"""New-book posts read by a person or an agent, for posts too free-form for the scrapers.

Bookstores announce new books in prose ("«በጊዜ መካከል» — አዲሱ የእስከዳር ግርማይ መጽሐፍ …") and
BookTok captions are no better, so the regex-based Telegram scraper misses most of them.
This tool fetches the posts; whoever reads them writes down the books; the tool then keeps
only books whose title and author are written in the post, and adds them to BOOKS_FILE,
which the "posts" source (src/scrapers/posts.py) feeds into data/ethiopian_books.csv.

    python -m src.posts fetch [TIKTOK_VIDEO_URL ...]   # writes tmp/posts.json
    # read tmp/posts.json, write tmp/found_books.json:
    #   [{"post": "<post url>", "title": "...", "author": "...", "language": "am"}, ...]
    python -m src.posts add tmp/found_books.json

Posts already looked at are listed in SEEN_FILE, with what was taken from each.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import date
from typing import Dict, List, Optional

import requests

from .scrapers.telegram import CHANNELS, TelegramScraper

BOOKS_FILE = "data/post_books.csv"
BOOKS_FIELDS = ["title", "author", "language", "source", "url", "found_on"]
SEEN_FILE = "data/posts_seen.csv"
SEEN_FIELDS = ["url", "checked_on", "books"]
POSTS_FILE = "tmp/posts.json"

# Bookstore channels whose new-book posts are prose. PDF-sharing channels are left out.
TELEGRAM_CHANNELS = [c.username for c in CHANNELS if c.link_posts]
TELEGRAM_PAGES = 3  # ~20 posts a page: enough for a week of Jafer Books
TIKTOK_URL = re.compile(r"https://(?:www\.)?tiktok\.com/@([\w.-]+)/(?:video|photo)/(\d+)")
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131 Safari/537.36")


def _read_csv(path: str) -> List[dict]:
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write_csv(path: str, fields: List[str], rows: List[dict]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _letters(s: str) -> str:
    """Lowercase letters and digits only, for checking that a name occurs in a post."""
    return re.sub(r"[\W_]+", "", (s or "").lower())


# ---------------------------------------------------------------- fetching
def telegram_posts() -> List[dict]:
    tg = TelegramScraper()
    posts = []
    for channel in TELEGRAM_CHANNELS:
        before = None
        for _ in range(TELEGRAM_PAGES):
            page = tg._get(f"https://t.me/s/{channel}" + (f"?before={before}" if before else ""))
            batch = tg._parse_page(page) if page else []
            if not batch:
                break
            posts += [{"url": p["url"], "source": "Telegram", "text": p["text"], "mentions": []}
                      for p in batch if p["text"].strip()]
            before = min(p["id"] for p in batch)
            time.sleep(1)
    return posts


def tiktok_post(url: str) -> Optional[dict]:
    m = TIKTOK_URL.match(url)
    if not m:
        print(f"Not a TikTok video URL: {url}", file=sys.stderr)
        return None
    url = f"https://www.tiktok.com/@{m.group(1)}/video/{m.group(2)}"
    resp = requests.get(url, headers={"User-Agent": BROWSER_UA}, timeout=30)
    data = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', resp.text, re.S)
    try:
        item = json.loads(data.group(1))["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
    except (AttributeError, KeyError, ValueError):
        print(f"Couldn't read the caption of {url}", file=sys.stderr)
        return None
    return {"url": url, "source": "TikTok", "text": item.get("desc", ""),
            "mentions": [t["userUniqueId"] for t in item.get("textExtra") or [] if t.get("userUniqueId")]}


def fetch(tiktok_urls: List[str]):
    seen = {r["url"] for r in _read_csv(SEEN_FILE)}
    posts = telegram_posts()
    for url in tiktok_urls:
        if (post := tiktok_post(url)) and post["text"].strip():
            posts.append(post)
        time.sleep(1)
    new = list({p["url"]: p for p in posts if p["url"] not in seen}.values())
    os.makedirs(os.path.dirname(POSTS_FILE), exist_ok=True)
    with open(POSTS_FILE, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=1)
    print(f"{len(new)} posts not looked at before written to {POSTS_FILE}.")


# ---------------------------------------------------------------- adding
def check(found: dict, post: dict) -> Optional[dict]:
    """The book as a BOOKS_FILE row, or None unless the post itself gives title and author."""
    title = re.sub(r"\s+", " ", (found.get("title") or "").strip(" \"'«»“”‘’"))
    author = (found.get("author") or "").strip()
    if author.startswith("@") or (author and " " not in author):  # a handle: "@Fanta-Emu"
        author = re.sub(r"[@_.\-]+", " ", author)
    author = re.sub(r"\s+", " ", author).strip()
    text = _letters(post["text"]) + "|" + "|".join(_letters(h) for h in post.get("mentions", []))
    if not title or not author or _letters(title) not in text or _letters(author) not in text:
        return None
    if not re.search(r"[ሀ-፿]", author) and author.islower():
        author = author.title()  # "fanta emu" -> "Fanta Emu"; main.py adds the fidel spelling
    language = found.get("language") if found.get("language") in ("am", "gez", "en") else "am"
    return {"title": title, "author": author, "language": language, "source": post["source"],
            "url": post["url"], "found_on": date.today().isoformat()}


def add(found_file: str):
    with open(POSTS_FILE, encoding="utf-8") as f:
        posts: Dict[str, dict] = {p["url"]: p for p in json.load(f)}
    with open(found_file, encoding="utf-8") as f:
        found = json.load(f)

    books = _read_csv(BOOKS_FILE)
    have = {(_letters(b["title"]), _letters(b["author"])) for b in books}
    taken: Dict[str, List[str]] = {url: [] for url in posts}
    for item in found:
        post = posts.get(item.get("post", ""))
        row = check(item, post) if post else None
        if not row:
            print(f"Dropped {item}: title or author not in the post")
            continue
        taken[post["url"]].append(f"{row['title']} / {row['author']}")
        if (_letters(row["title"]), _letters(row["author"])) not in have:
            have.add((_letters(row["title"]), _letters(row["author"])))
            books.append(row)
            print(f"Added {row['title']} / {row['author']}")

    _write_csv(BOOKS_FILE, BOOKS_FIELDS, books)
    seen = _read_csv(SEEN_FILE) + [{"url": url, "checked_on": date.today().isoformat(), "books": " | ".join(t)}
                                   for url, t in taken.items()]
    _write_csv(SEEN_FILE, SEEN_FIELDS, seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch", help="fetch new posts").add_argument("tiktok_urls", nargs="*")
    sub.add_parser("add", help="add the books found in the posts").add_argument("found_file")
    args = parser.parse_args()
    fetch(args.tiktok_urls) if args.command == "fetch" else add(args.found_file)


if __name__ == "__main__":
    main()
