"""New-book posts read by a person or an agent, for posts too free-form for the scrapers.

Bookstores announce new books in prose ("«በጊዜ መካከል» — አዲሱ የእስከዳር ግርማይ መጽሐፍ …") and
BookTok captions are no better, so the regex-based Telegram scraper misses most of them.
This tool fetches the posts; whoever reads them writes down the books; the tool then keeps
only books whose title and author are written in the post, and adds them to BOOKS_FILE,
which the "posts" source (src/scrapers/posts.py) feeds into data/ethiopian_books.csv.

    python -m src.posts fetch [TIKTOK_VIDEO_URL ...]   # writes tmp/posts.json
    # read tmp/posts.json (and look at the images it lists), write tmp/found_books.json:
    #   [{"post": "<post url>", "title": "...", "author": "...", "language": "am",
    #     "image": "tmp/images/<file>"}, ...]        # "image" only when it shows the cover
    python -m src.posts add tmp/found_books.json

Posts already looked at are listed in SEEN_FILE, with what was taken from each.

Covers are copied into COVERS_DIR and linked from raw.githubusercontent.com: Telegram and
TikTok image links stop working after a while, and litloop loads covers from the link.
Giving a book that is already in BOOKS_FILE again, with an image, sets its cover.
"""
import hashlib
import shutil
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

from .scrapers.telegram import _MSG, CHANNELS, TelegramScraper

BOOKS_FILE = "data/post_books.csv"
BOOKS_FIELDS = ["title", "author", "language", "source", "url", "cover_image", "found_on"]
SEEN_FILE = "data/posts_seen.csv"
SEEN_FIELDS = ["url", "checked_on", "books"]
POSTS_FILE = "tmp/posts.json"
IMAGES_DIR = "tmp/images"
COVERS_DIR = "data/covers"
COVERS_URL = "https://raw.githubusercontent.com/nebiyuelias1/book-scraper/main/data/covers/"
MAX_IMAGE_BYTES = 5_000_000
IMAGE_TYPES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"RIFF": ".webp"}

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
_TG_IMAGE = re.compile(r"tgme_widget_message_(?:photo_wrap|video_thumb)[^>]*?background-image:url\('(https://[^']+)'\)")


def telegram_images(page: str) -> Dict[str, List[str]]:
    """Post url -> its photo and video-thumbnail links, from a t.me/s/<channel> page."""
    images = {}
    for post, block in _MSG.findall(page):
        images[f"https://t.me/{post}"] = _TG_IMAGE.findall(block)
    return images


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
            images = telegram_images(page)
            posts += [{"url": p["url"], "source": "Telegram", "text": p["text"], "mentions": [],
                       "image_links": images.get(p["url"], [])}
                      for p in batch if p["text"].strip()]
            before = min(p["id"] for p in batch)
            time.sleep(1)
    return posts


def download_images(post: dict):
    """Saves the post's images into IMAGES_DIR and lists the files under post["images"]."""
    os.makedirs(IMAGES_DIR, exist_ok=True)
    slug = re.sub(r"\W+", "-", post["url"].split("://", 1)[1]).strip("-")
    post["images"] = []
    for n, link in enumerate(post.pop("image_links", [])[:6], 1):
        try:
            data = requests.get(link, headers={"User-Agent": BROWSER_UA}, timeout=30).content
        except requests.RequestException:
            continue
        ext = next((e for magic, e in IMAGE_TYPES.items() if data.startswith(magic)), None)
        if ext and len(data) <= MAX_IMAGE_BYTES:
            path = os.path.join(IMAGES_DIR, f"{slug}-{n}{ext}")
            with open(path, "wb") as f:
                f.write(data)
            post["images"].append(path)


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
    video = item.get("video") or {}
    photos = [i["imageURL"]["urlList"][0] for i in (item.get("imagePost") or {}).get("images", [])
              if (i.get("imageURL") or {}).get("urlList")]
    return {"url": url, "source": "TikTok", "text": item.get("desc", ""),
            "mentions": [t["userUniqueId"] for t in item.get("textExtra") or [] if t.get("userUniqueId")],
            "image_links": photos or [c for c in (video.get("originCover"), video.get("cover")) if c][:1]}


def fetch(tiktok_urls: List[str]):
    seen = {r["url"] for r in _read_csv(SEEN_FILE)}
    posts = telegram_posts()
    for url in tiktok_urls:
        if (post := tiktok_post(url)) and post["text"].strip():
            posts.append(post)
        time.sleep(1)
    new = list({p["url"]: p for p in posts if p["url"] not in seen}.values())
    for post in new:
        download_images(post)
    os.makedirs(os.path.dirname(POSTS_FILE), exist_ok=True)
    with open(POSTS_FILE, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=1)
    print(f"{len(new)} posts not looked at before written to {POSTS_FILE}.")


# ---------------------------------------------------------------- adding
def save_cover(image: str, post: dict) -> Optional[str]:
    """Copies one of the post's downloaded images into COVERS_DIR; its raw.githubusercontent link."""
    if image not in post.get("images", []):
        return None
    with open(image, "rb") as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:16]
    name = digest + os.path.splitext(image)[1]
    os.makedirs(COVERS_DIR, exist_ok=True)
    shutil.copyfile(image, os.path.join(COVERS_DIR, name))
    return COVERS_URL + name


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
    have = {(_letters(b["title"]), _letters(b["author"])): b for b in books}
    taken: Dict[str, List[str]] = {url: [] for url in posts}
    for item in found:
        post = posts.get(item.get("post", ""))
        row = check(item, post) if post else None
        if not row:
            print(f"Dropped {item}: title or author not in the post")
            continue
        taken[post["url"]].append(f"{row['title']} / {row['author']}")
        if item.get("image"):
            row["cover_image"] = save_cover(item["image"], post) or ""
            if not row["cover_image"]:
                print(f"Cover {item['image']} isn't one of the images of {post['url']}")
        key = (_letters(row["title"]), _letters(row["author"]))
        if key not in have:
            have[key] = row
            books.append(row)
            print(f"Added {row['title']} / {row['author']}")
        elif row.get("cover_image") and not have[key].get("cover_image"):
            have[key]["cover_image"] = row["cover_image"]
            print(f"Cover set for {row['title']} / {row['author']}")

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
