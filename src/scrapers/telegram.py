"""Book metadata from public Telegram channels (via the t.me/s/<channel> web preview).

Posts are free text, so extraction is heuristic, in decreasing order of reliability:

1. Labeled posts: "📚ርዕስ:- … / 📝ደራሲ:- … / 📖የገፅ ብዛት:- …"  (kept as-is)
2. PDF file names: "ርዕስ_በደራሲ.pdf"                          (author must be a known author)
3. Prose: «ርዕስ» የተሰኘ … በ<author> የተጻፈ                      (author must be a known author)

"Known authors" come from the other sources' results, passed in by main.py, which also
lets a truncated name ("እመቤት አብዲሳ") be completed to the canonical one.
"""
import html as htmllib
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

import requests

from .base_scraper import BaseScraper
from ..amharic_text import ETHIOPIC, KnownAuthors, first_name_key, skel, split_script
from ..models import Book


@dataclass(frozen=True)
class Channel:
    username: str
    # PDF-sharing channels distribute copyrighted books; take metadata only, never link.
    link_posts: bool = True


CHANNELS = [
    Channel("jafbok"),                       # Jafer Books (bookstore)
    Channel("betmetsahfte"),                 # Arganon bookstore
    Channel("waliabookstore"),
    Channel("fanosbookstore"),
    Channel("Bakosbookstore"),
    Channel("addisbooks"),
    Channel("etbookreview"),                 # Ethio Book Review
    Channel("bookstoresaz", link_posts=False),
    Channel("amharic_book_pdf_metsahaft", link_posts=False),
    Channel("ethiopian_amharic_pdf_books", link_posts=False),
]

# ---------------------------------------------------------------- extraction patterns
_SEP = r"\s*[:፡፦\-–—=]+\s*"
_PRE = r"^[^\wሀ-፿]*"  # leading emoji / bullets
_LABELS = {
    "title": r"(?:የመጽሐፉ|የመፅሐፉ|የመጽሐፍ|የመፅሐፍ|የመፅሃፉ|የመጽሃፉ)?\s*(?:ርዕስ|ርእስ|ርዕሱ|ርእሱ|ስም)|title|book",
    "author": r"ደራሲ(?:ው|ዋ|ያን)?|ጸሐፊ|ፀሐፊ|ጸሃፊ|ፀሃፊ|ፀሀፊ|አዘጋጅ|author|writer",
    "translator": r"ተርጓሚ(?:ው)?|ትርጉም|translator",
    "pages": r"(?:የ)?(?:ገፅ|ገጽ|ገፆች|ገጾች)(?:\s*ብዛት)?|ብዛት|pages?",
    "genre": r"ዘውግ|ይዘት|genre",
    "year": r"(?:የ)?(?:ህትመት|ኅትመት|ሕትመት|ሕትመቱ|ህትመቱ)\s*(?:ዘመን|ዓመት|አመት|ዘመኑ)|ዓመት|አመት|ዓ\.?ም\.?|year",
    "publisher": r"አሳታሚ(?:ው)?|publisher",
}
_LINE = {k: re.compile(_PRE + r"(?:" + v + r")" + _SEP + r"(.+)$", re.I) for k, v in _LABELS.items()}
_HONORIFIC = r"(?:መጋቤ|ዲያቆን|ዲ/ን|ቀሲስ|አባ|መምህር|ዶ/ር|ዶክተር|ፕሮፌሰር|ኢንጂነር|ኢንጅነር|ሊቀ|መልአከ|ብፁዕ|መጋቢ|ፓስተር|ነቢይ|ሐዋርያ|ቄስ)"
_DROP_PREFIX = re.compile(r"^(?:ጋሽ|ደራሲ|ደራሲና|ጋዜጠኛ|ጋዜጠኛና|ገጣሚ|ገጣሚና|አቶ|ወ/ሮ|ወይዘሮ|ወ/ት)\s+")
_JUNK = re.compile(r"@\w+|https?://\S+|#\S*|[\U0001F000-\U0001FFFF☀-➿️‍★☆✓✔➤►◄◆•▪|]+")

_Q = r"[«\"“‹]([^«»\"“”‹›\n]{2,60})[»\"”›]"
_TITLE_PROSE = re.compile(_Q + r"\s*(?:የተሰኘ|የተሰኙ|የተሰኘው|የተሰኘችው|የተባለ|የተባለው|በሚል|የሚል|መጽሐፍ|መፅሐፍ|መጽሃፍ|መፅሃፍ|ልብወለድ|ልቦለድ|የግጥም)")
_NAME = r"([^\s«»\"“”,፣።]+\s+[^\s«»\"“”,፣።]+(?:\s+(?!የ|መጽ|መፅ|አዲስ|ሥራ|ስራ|መጽሐፍ)[^\s«»\"“”,፣።]+)?)"
_AUTHOR_PROSE = [
    re.compile(r"(?:ደራሲ|ጸሐፊ|ፀሐፊ|ገጣሚ)\s+" + _NAME + r"\s+(?:የተጻፈ|የተፃፈ|የተዘጋጀ|አዲስ|የመጀመሪያ|ሁለተኛ|ሦስተኛ|ሶስተኛ|አራተኛ|አምስተኛ|[«\"“])"),
    re.compile(r"በ(?:ደራሲ\s+)?" + _NAME + r"\s+(?:የተጻፈ|የተፃፈ|የተዘጋጀ|ተጽፎ|ተፅፎ|ተዘጋጅቶ|የተደረሰ)"),
    re.compile(r"(?:ደራሲ|ጸሐፊ|ፀሐፊ)\s+([^\s«»\"“”,፣።]+\s+[^\s«»\"“”,፣።]+)"),
]
_STOP_AUTHOR = re.compile(r"^(?:የ|በ\S*ኩል)|መጽሐፍ|መፅሐፍ|መደብር|ዝግጅት|ቅዳሜ|እሁድ|ሐሙስ|አዲሱ|ሥነ|ስነ")
_MSG = re.compile(r'<div class="tgme_widget_message [^"]*"[^>]*data-post="([^"]+)"(.*?)'
                  r'(?=<div class="tgme_widget_message [^"]*"[^>]*data-post="|\Z)', re.S)


def _clean(v: Optional[str]) -> str:
    v = _JUNK.sub(" ", v or "")
    return re.sub(r"\s+", " ", v).strip(" .,:;-–—፡፦።\"'“”«»")


def _clean_author(a: Optional[str]) -> str:
    a = re.sub(r"\(.*?\)", "", _clean(a)).strip()
    m = re.match(r"^በ(" + _HONORIFIC + r".*)$", a)
    if m:
        a = m.group(1)
    for _ in range(2):
        a = _DROP_PREFIX.sub("", a)
    return a.strip()


def _plausible_title(t: str) -> bool:
    return bool(t) and len(t) <= 90 and len(t.split()) <= 12 and not re.search(r"\d{9,}|ብር\b|ETB", t)


def _plausible_author(a: str) -> bool:
    return bool(a) and 2 <= len(a) <= 60 and 1 <= len(a.split()) <= 6 and not re.search(r"\d", a)


def _ec_to_gregorian(year: str) -> Optional[str]:
    """Ethiopian-calendar year -> Gregorian (most of EC year Y falls in Y+8)."""
    y = int(year)
    return str(y + 8) if 1900 <= y <= 2030 else None


class TelegramScraper(BaseScraper):
    def __init__(self, known_authors: Iterable[str] = (), channels: List[Channel] = None,
                 delay: float = 1.0):
        self.known = KnownAuthors(known_authors)
        self.channels = channels or CHANNELS
        self.delay = delay
        self.headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

    # ------------------------------------------------------------ fetching
    def _get(self, url: str) -> Optional[str]:
        for attempt in range(5):
            try:
                resp = requests.get(url, headers=self.headers, timeout=40)
                if resp.status_code == 200:
                    return resp.text
                print(f"[Telegram] HTTP {resp.status_code} for {url}")
            except requests.RequestException as e:
                print(f"[Telegram] retry {attempt + 1} {url}: {e}")
            time.sleep(10 * (attempt + 1))
        return None

    @staticmethod
    def _parse_page(page: str) -> List[dict]:
        def text_of(fragment: str) -> str:
            fragment = re.sub(r"<br\s*/?>", "\n", fragment)
            return htmllib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()

        posts = []
        for post, blk in _MSG.findall(page):
            text = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', blk, re.S)
            docs = re.findall(r"tgme_widget_message_document_title[^>]*>(.*?)</div>", blk, re.S)
            posts.append({"id": int(post.rsplit("/", 1)[1]), "url": f"https://t.me/{post}",
                          "text": text_of(text.group(1)) if text else "",
                          "docs": [text_of(d) for d in docs]})
        return posts

    def fetch_channel(self, username: str) -> List[dict]:
        posts: Dict[int, dict] = {}
        before = None
        while True:
            page = self._get(f"https://t.me/s/{username}" + (f"?before={before}" if before else ""))
            if page is None:
                if not before:
                    break
                # Unreachable page: skip past this stretch of history rather than stopping.
                print(f"[Telegram] {username}: giving up on posts before {before}, skipping 20.")
                before -= 20
                if before <= 1:
                    break
                continue
            batch = [p for p in self._parse_page(page) if p["id"] not in posts]
            if not batch:
                break
            posts.update({p["id"]: p for p in batch})
            before = min(p["id"] for p in batch)
            if len(posts) % 500 < 20:
                print(f"[Telegram] {username}: {len(posts)} posts...")
            if before <= 1:
                break
            time.sleep(self.delay)
        print(f"[Telegram] {username}: {len(posts)} posts total.")
        return list(posts.values())

    # ------------------------------------------------------------ extraction
    def _from_labels(self, text: str) -> Optional[dict]:
        lines = [ln.strip() for ln in text.split("\n")]
        found = {}
        for ln in lines:
            for key, rx in _LINE.items():
                if key not in found and (m := rx.match(ln)):
                    found[key] = m.group(1).strip()
                    break
        if "author" not in found:
            return None
        if "title" not in found:  # title is often the bare first line
            first = next((ln for ln in lines if ln), "")
            c = _clean(first)
            if (not any(rx.match(first) for rx in _LINE.values()) and _plausible_title(c)
                    and ETHIOPIC.search(c) and len(c.split()) <= 6):
                found["title"] = c
        if "title" not in found:
            return None
        # A second label left in the value ("መጽሐፍ: ርዕስ :- X")
        found["title"] = re.sub(r"^.*?(?:ርዕስ|ርእስ)\s*[:፡፦\-–]+\s*", "", found["title"])
        raw_title = re.split(r'\s["“”»]\s|\s(?:ሁለተኛ|ሦስተኛ|ሶስተኛ|አራተኛ|አምስተኛ|\d+ኛ)\s*ዕትም|ለንባብ', found["title"])[0]
        title, title_en = split_script(_clean(raw_title))
        author = _clean_author(found["author"])
        if not (_plausible_title(title) and ETHIOPIC.search(title) and _plausible_author(author)):
            return None
        rec = {"title": _clean(title), "title_en": _clean(title_en) or None,
               "author": self.known.resolve(author) or author, "category": [], "rank": 0}
        if found.get("genre"):
            rec["category"] = [_clean(found["genre"])]
        if found.get("publisher"):
            rec["publisher"] = _clean(found["publisher"])
        if (pm := re.search(r"\d{2,4}", found.get("pages", ""))) and 10 <= int(pm.group(0)) <= 3000:
            rec["page_count"] = int(pm.group(0))
        if ym := re.search(r"(19|20)\d\d", found.get("year", "")):
            rec["published_at"] = _ec_to_gregorian(ym.group(0))
        body = [ln for ln in lines if len(ln) > 60 and not any(rx.match(ln) for rx in _LINE.values())]
        desc = _clean(" ".join(body))
        if len(desc) > 80:
            rec["description"] = desc[:1500]
        return rec

    def _from_pdf_name(self, name: str) -> Optional[dict]:
        base = re.sub(r"\.pdf$", "", name, flags=re.I)
        base = _clean(re.sub(r"\(\d+\)|\bpdf\b|@\w+|\bfull\b", " ", re.sub(r"[_\-\.]+", " ", base), flags=re.I))
        if not ETHIOPIC.search(base) or re.match(r"^\d", base) or re.search(r"audio|ክፍል|part", base, re.I):
            return None
        words = base.split()
        # Every "በ…" could start the author ("ደራሲው በዓሉ ግርማ" vs "መዳን በማንም የለም በ…"):
        # try each split, with and without the በ, and accept the first known author.
        for i in range(1, len(words)):
            if not words[i].startswith("በ") or len(words[i]) < 2:
                continue
            title = " ".join(words[:i])
            for cand in (" ".join([words[i][1:]] + words[i + 1:]), " ".join(words[i:])):
                cand = " ".join(w for w in _clean_author(cand).split() if ETHIOPIC.search(w) or "/" in w)
                full = self.known.resolve(cand)
                if full and _plausible_title(title):
                    t, t_en = split_script(title)
                    return {"title": _clean(t), "title_en": _clean(t_en) or None, "author": full,
                            "category": [], "rank": 1}
        return None

    def _from_prose(self, text: str) -> Optional[dict]:
        tm = _TITLE_PROSE.search(text)
        if not tm:
            return None
        title = _clean(tm.group(1))
        if not (_plausible_title(title) and ETHIOPIC.search(title)):
            return None
        for rx in _AUTHOR_PROSE:
            if am := rx.search(text):
                cand = _clean_author(am.group(1))
                if _STOP_AUTHOR.search(cand):
                    continue
                full = self.known.resolve(cand)
                if full:
                    t, t_en = split_script(title)
                    return {"title": _clean(t), "title_en": _clean(t_en) or None, "author": full,
                            "category": [], "rank": 2}
        return None

    def extract(self, post: dict) -> List[dict]:
        rec = self._from_labels(post["text"])
        if rec:
            return [rec]
        recs = [r for r in (self._from_pdf_name(d) for d in post["docs"]) if r]
        if not recs and (r := self._from_prose(post["text"])):
            recs = [r]
        return recs

    # ------------------------------------------------------------ main entry
    def scrape(self, limit: int = 100) -> List[Book]:
        print(f"[Telegram] {len(self.known)} known authors for validation.")
        with ThreadPoolExecutor(max_workers=4) as pool:
            fetched = dict(zip(self.channels, pool.map(lambda c: self.fetch_channel(c.username), self.channels)))

        # Several posts often describe the same book: merge, preferring labeled posts.
        merged: Dict[tuple, dict] = {}
        for channel, posts in fetched.items():
            for post in sorted(posts, key=lambda p: -p["id"]):
                for rec in self.extract(post):
                    rec["url"] = post["url"] if channel.link_posts else None
                    key = (skel(rec["title"]), first_name_key(rec["author"]))
                    cur = merged.get(key)
                    if cur is None:
                        merged[key] = rec
                        continue
                    better, worse = (rec, cur) if rec["rank"] < cur["rank"] else (cur, rec)
                    for k, v in worse.items():
                        if v and not better.get(k):
                            better[k] = v
                    merged[key] = better

        books = []
        for rec in list(merged.values())[:limit]:
            rec.pop("rank")
            books.append(Book(source="Telegram", **rec))
        print(f"[Telegram] {len(books)} books extracted.")
        return books
