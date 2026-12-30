"""New-book posts read by a person or an agent, for posts too free-form for the scrapers.

Bookstores announce new books in prose ("«በጊዜ መካከል» — አዲሱ የእስከዳር ግርማይ መጽሐፍ …") and
BookTok captions are no better, so the regex-based Telegram scraper misses most of them.
This tool fetches the posts; whoever reads them writes down the books; the tool then keeps
only books whose title and author are written in the post, and adds them to BOOKS_FILE,
which the "posts" source (src/scrapers/posts.py) feeds into data/ethiopian_books.csv.

    python -m src.posts fetch [TIKTOK_VIDEO_URL ...]   # writes tmp/posts.json
    python -m src.posts fetch --since 2026-01-01       # older posts too, back to that day
    # read tmp/posts.json (and look at the images it lists), write tmp/found_books.json:
    #   [{"post": "<post url>", "title": "...", "author": "...", "language": "am",
    #     "image": "tmp/images/<file>"}, ...]        # "image" only when it shows the cover
    #   optional, when the post gives them: "title_en", "description", "publisher",
    #   "published_at" (YYYY or YYYY-MM-DD), "page_count", "isbn", "category" (["Fiction", ...])
    python -m src.posts grid IMAGE                     # copy with a pixel grid, to read corners off
    python -m src.posts crop IMAGE X,Y X,Y X,Y X,Y     # cut out a cover: corners TL TR BR BL
        [--erase X,Y,W,H ...]                          # paint over fingers etc. (crop's pixels)
    python -m src.posts add tmp/found_books.json

Posts already looked at are listed in SEEN_FILE, with what was taken from each.

Covers are copied into COVERS_DIR and linked from raw.githubusercontent.com: Telegram and
TikTok image links stop working after a while, and litloop loads covers from the link.
Giving a book that is already in BOOKS_FILE again fills in what it is missing (cover, description …).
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
BOOKS_FIELDS = ["title", "author", "language", "title_en", "description", "publisher", "published_at",
                "page_count", "isbn", "category", "source", "url", "cover_image", "found_on"]
# Optional details a post may give, as litloop's books table has them. Each is kept only when
# the post shows it (EXTRA_CHECKS); the description is the reader's summary of the post.
DESCRIPTION_MAX = 700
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


_TG_DATE = re.compile(r'<time datetime="(\d{4}-\d\d-\d\d)')


def telegram_images(page: str) -> Dict[str, List[str]]:
    """Post url -> its photo and video-thumbnail links, from a t.me/s/<channel> page."""
    images = {}
    for post, block in _MSG.findall(page):
        images[f"https://t.me/{post}"] = _TG_IMAGE.findall(block)
    return images


def telegram_dates(page: str) -> Dict[str, str]:
    """Post url -> the day it was posted (YYYY-MM-DD)."""
    dates = {}
    for post, block in _MSG.findall(page):
        if m := _TG_DATE.search(block):
            dates[f"https://t.me/{post}"] = m.group(1)
    return dates


def telegram_posts(since: Optional[str] = None) -> List[dict]:
    """The channels' latest posts: TELEGRAM_PAGES pages, or back to the day `since`."""
    tg = TelegramScraper()
    posts = []
    for channel in TELEGRAM_CHANNELS:
        before, pages = None, 0
        while since or pages < TELEGRAM_PAGES:
            page = tg._get(f"https://t.me/s/{channel}" + (f"?before={before}" if before else ""))
            batch = tg._parse_page(page) if page else []
            if not batch:
                break
            pages += 1
            images, dates = telegram_images(page), telegram_dates(page)
            posts += [{"url": p["url"], "source": "Telegram", "posted_on": dates.get(p["url"], ""),
                       "text": p["text"], "mentions": [], "image_links": images.get(p["url"], [])}
                      for p in batch if p["text"].strip() and (not since or dates.get(p["url"], "9") >= since)]
            before = min(p["id"] for p in batch)
            oldest = min((dates[p["url"]] for p in batch if p["url"] in dates), default="")
            if since and oldest and oldest < since:
                break
            if pages % 10 == 0:
                print(f"[posts] {channel}: back to {oldest}...")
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


def fetch(tiktok_urls: List[str], since: Optional[str] = None):
    seen = {r["url"] for r in _read_csv(SEEN_FILE)}
    posts = telegram_posts(since)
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


# ---------------------------------------------------------------- covers
CROPS_DIR = "tmp/crops"
GRID_DIR = "tmp/grid"


def grid(image: str) -> str:
    """A copy of the image with a labelled line every 50 px, for reading corner positions off."""
    from PIL import Image, ImageDraw
    img = Image.open(image).convert("RGB")
    draw = ImageDraw.Draw(img)
    for x in range(0, img.width, 50):
        draw.line([(x, 0), (x, img.height)], fill=(255, 0, 0) if x % 100 == 0 else (255, 160, 160), width=1)
        if x % 100 == 0:
            draw.text((x + 2, 2), str(x), fill=(255, 255, 0))
    for y in range(0, img.height, 50):
        draw.line([(0, y), (img.width, y)], fill=(0, 0, 255) if y % 100 == 0 else (160, 160, 255), width=1)
        if y % 100 == 0:
            draw.text((2, y + 2), str(y), fill=(0, 255, 255))
    os.makedirs(GRID_DIR, exist_ok=True)
    out = os.path.join(GRID_DIR, os.path.splitext(os.path.basename(image))[0] + ".png")
    img.save(out)
    return out


def crop(image: str, corners: List[str], erase: Optional[List[str]] = None) -> str:
    """Cuts the quadrilateral (top-left, top-right, bottom-right, bottom-left) out of the photo
    and straightens it into a flat rectangle, like a scan of the cover. Each erase box
    (X,Y,W,H in the straightened cover) is filled in from the pixels around it, to remove a
    finger or thumb holding the book; draw a grid on a first crop to find the boxes."""
    import numpy as np
    from PIL import Image
    src = [tuple(float(v) for v in c.split(",")) for c in corners]
    (tl, tr, br, bl) = src
    dist = lambda a, b: ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
    w, h = int(max(dist(tl, tr), dist(bl, br))), int(max(dist(tl, bl), dist(tr, br)))
    dst = [(0, 0), (w, 0), (w, h), (0, h)]
    # Coefficients mapping each output pixel back to the photo (PIL's PERSPECTIVE transform).
    rows, rhs = [], []
    for (x, y), (u, v) in zip(dst, src):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        rhs += [u, v]
    coeffs = np.linalg.solve(np.array(rows), np.array(rhs))
    img = Image.open(image).convert("RGB")
    out_img = img.transform((w, h), Image.PERSPECTIVE, tuple(coeffs), Image.BICUBIC)
    if erase:
        import cv2
        mask = np.zeros((h, w), np.uint8)
        for box in erase:
            x, y, bw, bh = (int(v) for v in box.split(","))
            mask[max(y, 0):y + bh, max(x, 0):x + bw] = 255
        filled = cv2.inpaint(np.array(out_img)[:, :, ::-1], mask, 7, cv2.INPAINT_TELEA)
        out_img = Image.fromarray(filled[:, :, ::-1])
    os.makedirs(CROPS_DIR, exist_ok=True)
    out = os.path.join(CROPS_DIR, os.path.splitext(os.path.basename(image))[0] + "-crop.jpg")
    out_img.save(out, quality=92)
    print(f"{out} ({w}x{h})")
    return out


def _from_post(image: str, post: dict) -> bool:
    """True for one of the post's images, or a crop made from one of them."""
    stems = [os.path.splitext(os.path.basename(i))[0] for i in post.get("images", [])]
    name = os.path.splitext(os.path.basename(image))[0]
    return image in post.get("images", []) or (
        os.path.dirname(image) == CROPS_DIR and name.endswith("-crop") and name[:-5] in stems)


# ---------------------------------------------------------------- adding
def save_cover(image: str, post: dict) -> Optional[str]:
    """Copies one of the post's images (or a crop of one) into COVERS_DIR; its raw.githubusercontent link."""
    if not _from_post(image, post) or not os.path.exists(image):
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


def extras(found: dict, post: dict) -> dict:
    """The optional details of a found book that the post backs up; the rest are dropped."""
    text, digits = _letters(post["text"]), re.sub(r"\D", "", post["text"])
    out = {}
    for field in ("title_en", "publisher"):
        value = re.sub(r"\s+", " ", str(found.get(field) or "")).strip(" \"'«»“”")
        if value and _letters(value) in text:
            out[field] = value
    isbn = re.sub(r"[^\dX]", "", str(found.get("isbn") or "").upper())
    if len(isbn) in (10, 13) and isbn.rstrip("X") in digits:
        out["isbn"] = isbn
    pages = str(found.get("page_count") or "").strip()
    if pages.isdigit() and 20 <= int(pages) <= 3000 and re.search(rf"(?<!\d){pages}(?!\d)", post["text"]):
        out["page_count"] = pages
    published = str(found.get("published_at") or "").strip()
    if re.fullmatch(r"(1[89]|20)\d\d(-\d\d-\d\d)?", published) and published[:4] in post["text"]:
        out["published_at"] = published
    description = re.sub(r"\s+", " ", str(found.get("description") or "")).strip()
    if description:
        out["description"] = description[:DESCRIPTION_MAX].rsplit(" ", 1)[0] + "…" \
            if len(description) > DESCRIPTION_MAX else description
    category = found.get("category") or []
    if isinstance(category, str):
        category = [category]
    category = [c.strip() for c in category if isinstance(c, str) and c.strip() and "|" not in c]
    if category:
        out["category"] = "|".join(category[:4])
    return out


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
        row.update(extras(item, post))
        if item.get("image"):
            row["cover_image"] = save_cover(item["image"], post) or ""
            if not row["cover_image"]:
                print(f"Cover {item['image']} isn't one of the images of {post['url']}")
        key = (_letters(row["title"]), _letters(row["author"]))
        if key not in have:
            have[key] = row
            books.append(row)
            print(f"Added {row['title']} / {row['author']}")
        else:  # a book already added: fill in what it was missing (a cover, a description …)
            filled = [f for f in BOOKS_FIELDS if row.get(f) and not have[key].get(f)]
            for f in filled:
                have[key][f] = row[f]
            if filled:
                print(f"Set {', '.join(filled)} for {row['title']} / {row['author']}")

    _write_csv(BOOKS_FILE, BOOKS_FIELDS, books)
    seen = _read_csv(SEEN_FILE) + [{"url": url, "checked_on": date.today().isoformat(), "books": " | ".join(t)}
                                   for url, t in taken.items()]
    _write_csv(SEEN_FILE, SEEN_FIELDS, seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="fetch new posts")
    f.add_argument("tiktok_urls", nargs="*")
    f.add_argument("--since", metavar="YYYY-MM-DD", help="go back through the channels to this day")
    sub.add_parser("add", help="add the books found in the posts").add_argument("found_file")
    sub.add_parser("grid", help="draw a pixel grid on an image").add_argument("image")
    c = sub.add_parser("crop", help="cut a cover out of a photo")
    c.add_argument("image")
    c.add_argument("corners", nargs=4, help="X,Y of the top-left, top-right, bottom-right, bottom-left corners")
    c.add_argument("--erase", nargs="+", metavar="X,Y,W,H", help="boxes in the crop to paint over")
    args = parser.parse_args()
    if args.command == "fetch":
        fetch(args.tiktok_urls, args.since)
    elif args.command == "add":
        add(args.found_file)
    elif args.command == "grid":
        print(grid(args.image))
    else:
        crop(args.image, args.corners, args.erase)


if __name__ == "__main__":
    main()
