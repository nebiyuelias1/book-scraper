"""Amharic text helpers shared by scrapers.

- ``lc_to_fidel``: reverse ALA-LC (Library of Congress) romanization back to Ethiopic
  script. Library catalogues (Open Library, LoC, WorldCat) store Amharic titles as e.g.
  "Ṭequr dam"; this turns them back into "ጥቁር ደም".
- ``skel`` / ``authors_match``: spelling-variant-insensitive matching (ሀ/ሐ/ኀ, ሰ/ሠ, አ/ዐ,
  ጸ/ፀ and vowel-order variants) for deduplication.
- ``KnownAuthors``: canonical author names, used to validate/complete names pulled out of
  free text (e.g. Telegram posts).
"""
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, Optional, Tuple

ETHIOPIC = re.compile(r"[ሀ-፿]")

# ---------------------------------------------------------------- LC romanization -> fidel
_ROWS = {
    "h": 0x1200, "l": 0x1208, "ḥ": 0x1210, "m": 0x1218, "ś": 0x1220, "r": 0x1228,
    "s": 0x1230, "š": 0x1238, "q": 0x1240, "b": 0x1260, "v": 0x1268, "t": 0x1270,
    "č": 0x1278, "ḫ": 0x1280, "n": 0x1290, "ñ": 0x1298, "ʼ": 0x12A0, "k": 0x12A8,
    "x": 0x12B8, "w": 0x12C8, "ʻ": 0x12D0, "z": 0x12D8, "ž": 0x12E0, "y": 0x12E8,
    "d": 0x12F0, "ǧ": 0x1300, "g": 0x1308, "ṭ": 0x1320, "ċ": 0x1328, "P": 0x1330,
    "ṣ": 0x1338, "ṡ": 0x1340, "f": 0x1348, "p": 0x1350,
}
# LC vowel letters -> fidel order (ä=a 1st, u, i, ā 4th, é 5th, e/ə 6th, o)
_VOWELS = {"a": 0, "u": 1, "i": 2, "ā": 3, "é": 4, "e": 5, "o": 6}
_LABIAL_WA = {"q": 0x124B, "k": 0x12B3, "g": 0x1313, "ḫ": 0x128B}  # ቋ ኳ ጓ ኋ
_NO_LABIAL = {"ʼ", "w", "y", "ʻ", "h", "x"}
_PRE = [
    ("p̣", "P"), ("ṗ", "P"), ("ḳ", "q"), ("h̲", "ḫ"), ("ẖ", "ḫ"), ("ḵ", "x"),
    ("ʾ", "ʼ"), ("’", "ʼ"), ("'", "ʼ"), ("ʿ", "ʻ"), ("‘", "ʻ"),
    ("ä", "a"), ("ə", "e"), ("ǝ", "e"), ("ē", "é"), ("ê", "é"), ("è", "é"), ("á", "ā"), ("â", "ā"),
    ("c̣", "ċ"), ("ch", "č"), ("sh", "š"), ("zh", "ž"), ("j", "ǧ"),
]
_TOKEN = re.compile(r"[a-zʼʻāéšśčċñǧžṭṣṡḥḫPx]+")
_LC_MARKS = re.compile(r"[āéʼʻʾṭṣṡḥśščċñǧžḫẖṗḳḵäə̣̲]", re.I)


def _lc_norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s).lower()
    for a, b in _PRE:
        s = s.replace(a, b)
    s = unicodedata.normalize("NFC", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def _word_to_fidel(w: str) -> str:
    out, i, n = [], 0, len(w)
    while i < n:
        c = w[i]
        if c in _VOWELS:  # bare vowel -> glottal-stop row (አ)
            out.append(chr(_ROWS["ʼ"] + _VOWELS[c]))
            i += 1
        elif c not in _ROWS:
            out.append(c)
            i += 1
        elif c not in _NO_LABIAL and w[i + 1:i + 3] == "wā":  # labialised: ሏ ቧ ቋ ...
            out.append(chr(_LABIAL_WA[c]) if c in _LABIAL_WA else chr(_ROWS[c] + 7))
            i += 3
        elif i + 1 < n and w[i + 1] in _VOWELS:
            out.append(chr(_ROWS[c] + _VOWELS[w[i + 1]]))
            i += 2
        else:  # consonant without vowel -> 6th order
            out.append(chr(_ROWS[c] + 5))
            i += 1
    return "".join(out)


def lc_to_fidel(text: Optional[str]) -> Optional[str]:
    """Convert an ALA-LC romanized string to fidel.

    Returns None unless the input is clearly LC romanization (carries LC diacritics) and
    every letter could be mapped, so plain English like "Jane Austen" is left alone.
    """
    s = unicodedata.normalize("NFC", text or "").strip()
    if not s or ETHIOPIC.search(s) or not _LC_MARKS.search(s):
        return None
    s = _lc_norm(s.rstrip("=/:;, ").strip())
    out = _TOKEN.sub(lambda m: _word_to_fidel(m.group(0)), s)
    # Anything left that isn't fidel, digits or punctuation (e.g. the "ĭ" of a Russian
    # name) means the input wasn't Amharic LC romanization.
    return None if re.search(r"[^\u1200-\u137F\s\d.,:;!?()\[\]/&'\"«»\-]", out) else out


# ---------------------------------------------------------------- matching
_FOLD_ROWS = {0x1210: 0x1200, 0x1280: 0x1200, 0x1220: 0x1230, 0x12D0: 0x12A0, 0x1340: 0x1338}
_HONORIFIC = re.compile(
    r"^(ዲያቆን|ዲ/ን|ቀሲስ|አባ|መምህር|ዶ/ር|ዶክተር|ፕሮፌሰር|ፕ/ር|ኢንጂነር|ኢ/ር|ሊቀ|መጋቤ|መልአከ|ብፁዕ|ቄስ|ፓስተር|"
    r"ደራሲ|ጋሽ|አቶ|ወ/ሮ|ብላቴን|dr|prof)\.?$", re.I)


def fold(s: Optional[str]) -> str:
    """Fold Ethiopic homophones (ሐ/ኀ->ሀ, ሠ->ሰ, ዐ->አ, ፀ->ጸ, ሃ->ሀ, ኣ->አ); drop spaces/punctuation."""
    out = []
    for c in unicodedata.normalize("NFC", s or ""):
        o = ord(c)
        if 0x1200 <= o <= 0x135A:  # syllables only, not numerals
            base, order = o & ~7, o & 7
            base = _FOLD_ROWS.get(base, base)
            if base in (0x1200, 0x12A0) and order == 3:
                order = 0
            out.append(chr(base + order))
        elif c.isalnum():
            out.append(c.lower())
    return "".join(out)


def skel(s: Optional[str]) -> str:
    """Consonant skeleton: like ``fold`` but also ignores vowel order (ፍቅር == ፍቀር)."""
    out = []
    for c in fold(s):
        o = ord(c)
        out.append(chr(o & ~7) if 0x1200 <= o <= 0x135A and (o & 7) < 7 else c)
    return "".join(out)


def first_name_key(name: Optional[str]) -> str:
    toks = [t for t in (name or "").split() if not _HONORIFIC.match(t)]
    return skel(toks[0]) if toks else ""


def authors_match(a: Optional[str], b: Optional[str]) -> bool:
    """Loose author equality. Unknown/blank or cross-script names count as a match."""
    if not a or not b:
        return True
    if bool(ETHIOPIC.search(a)) != bool(ETHIOPIC.search(b)):
        return True
    return first_name_key(a) == first_name_key(b) or skel(a) in skel(b) or skel(b) in skel(a)


class KnownAuthors:
    """Canonical Ethiopic author names keyed by skeleton."""

    def __init__(self, names: Iterable[str] = ()):
        self._by_key = {}
        self.add_all(names)

    def add_all(self, names: Iterable[str]):
        for n in names:
            if n and ETHIOPIC.search(n) and 2 <= len(n.split()) <= 5:
                self._by_key.setdefault(skel(n), n.strip())

    def resolve(self, name: Optional[str]) -> Optional[str]:
        """Canonical name for ``name`` (exact, or unique prefix e.g. a 2-word truncation)."""
        if not name:
            return None
        k = skel(name)
        if k in self._by_key:
            return self._by_key[k]
        if len(name.split()) >= 2 and len(k) >= 4:
            hits = [v for kk, v in self._by_key.items() if kk.startswith(k)]
            if len(hits) == 1:
                return hits[0]
        return None

    def __len__(self):
        return len(self._by_key)


def split_script(text: str) -> Tuple[str, str]:
    """'ምስጢሩ The Secret' -> ('ምስጢሩ', 'The Secret')."""
    words = re.sub(r"[()]", " ", text).split()
    eth = " ".join(w for w in words if ETHIOPIC.search(w) or w.isdigit())
    lat = " ".join(w for w in words if re.search(r"[A-Za-z]", w) and not ETHIOPIC.search(w))
    return (eth, lat) if eth and lat else (" ".join(words), "")


# ---------------------------------------------------------------- duplicate detection
_SUBTITLE_SPLIT = re.compile(r"\s*[:፡(\[፣,]|\s*[-–—]+\s|\s[-–—]+")
_VOLUME_WORDS = {skel(w) for w in ("ቅጽ", "ቅፅ", "ክፍል", "ጥራዝ", "ቁ", "ቁጥር", "መጽሐፍ", "vol", "volume", "part", "book", "no")}
_NUMBER_WORDS = {
    skel(w): n
    for n, words in enumerate((
        ("አንድ", "አንደኛ", "one", "፩"), ("ሁለት", "ሁለተኛ", "ኹለት", "two", "፪"), ("ሦስት", "ሦስተኛ", "three", "፫"),
        ("አራት", "አራተኛ", "four", "፬"), ("አምስት", "አምስተኛ", "five", "፭"), ("ስድስት", "ስድስተኛ", "six", "፮"),
        ("ሰባት", "ሰባተኛ", "seven", "፯"), ("ስምንት", "ስምንተኛ", "eight", "፰"), ("ዘጠኝ", "ዘጠነኛ", "nine", "፱"),
        ("አሥር", "አሥረኛ", "ten", "፲")), 1)
    for w in words
}


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def volume_number(title: str) -> int:
    """Volume/part number of a title; 1 when it has none. Four-digit numbers are years."""
    words = re.findall(r"\w+", title or "")
    for i, w in enumerate(words):
        n = w[:-1] if w.endswith("ኛ") else w  # "2ኛ", "፪ኛ"
        value = int(n) if re.fullmatch(r"[0-9]{1,2}", n) else _NUMBER_WORDS.get(skel(n)) or _NUMBER_WORDS.get(skel(w))
        if value and i and (i == len(words) - 1 or skel(words[i - 1]) in _VOLUME_WORDS
                            or (w.endswith("ኛ") and skel(words[i + 1]) in _VOLUME_WORDS)):
            return value
    return 1


_AND_OTHERS = re.compile(r"\s+እና\s+ሌሎች(?:ም)?\s*$")
_ABRIDGED = skel("አጭር")


def _different_wording(a: str, b: str) -> bool:
    """True when the titles differ by a whole word or number rather than by spelling:
    "በሀገር ውስጥ …" / "በውጭ ሀገራት …", "የ17ቱ ቀን …" / "የ6ቱ ቀን …", "አጭር …" / "…"."""
    na, nb = (sorted(n for n in re.findall(r"[0-9]+", t) if len(n) < 4) for t in (a, b))
    if na and nb and na != nb:
        return True
    wa, wb = ([skel(w) for w in re.findall(r"\w+", t)] for t in (a, b))
    if (wa[:1] == [_ABRIDGED]) != (wb[:1] == [_ABRIDGED]):
        return True
    ja, jb = "".join(wa), "".join(wb)
    odd = lambda ws, others, joined: any(
        len(w) >= 3 and w not in joined and max((_ratio(w, o) for o in others), default=0) < 0.5 for w in ws)
    return odd(wa, wb, jb) and odd(wb, wa, ja)


def _same_author(a: str, b: str) -> bool:
    ta, tb = ([skel(t) for t in re.split(r"[\s.]+", re.sub(r"\(.*?\)", " ", n))
               if skel(t) and not _HONORIFIC.match(t)] for n in (a, b))
    ka, kb = "".join(ta), "".join(tb)
    if not ka or not kb:
        return False
    return (ka in kb or kb in ka or _ratio(ka, kb) >= 0.75
            or _ratio("".join(sorted(ta)), "".join(sorted(tb))) >= 0.9)  # name order swapped


class DuplicateIndex:
    """Finds a book already collected under a slightly different title or author spelling.

    Ignores spelling variants and a subtitle only one side has. Different volumes, or the
    same main title with two different subtitles, are different books.
    """

    TITLE_MIN = 0.88

    def __init__(self):
        self._books = []

    @staticmethod
    def _profile(title: str, author: Optional[str]):
        title = _AND_OTHERS.sub("", (title or "").strip())  # "X እና ሌሎች" (X and other stories)
        parts = _SUBTITLE_SPLIT.split(title, maxsplit=1)
        main, sub = skel(parts[0]), skel(parts[1]) if len(parts) > 1 else ""
        if len(main) < 2:
            main, sub = skel(title), ""
        author = "" if not author or author == "Unknown Author" else author
        return main, sub, skel(title), volume_number(title), author, parts[0], title

    def add(self, title: str, author: Optional[str]):
        self._books.append((self._profile(title, author), title, author))

    def find(self, title: str, author: Optional[str]) -> Optional[Tuple[str, Optional[str]]]:
        """The (title, author) already indexed that this book duplicates, or None."""
        new = self._profile(title, author)
        for old, old_title, old_author in self._books:
            if self._same_book(new, old):
                return old_title, old_author
        return None

    def _same_book(self, a, b) -> bool:
        (main, sub, full, vol, author, main_text, text), (o_main, o_sub, o_full, o_vol, o_author, o_main_text, o_text) = a, b
        if not full or not o_full or vol != o_vol:
            return False
        same_full = full == o_full or self._close(full, o_full)
        if not same_full:
            if sub and o_sub and _ratio(sub, o_sub) < 0.6:
                return False
            if not (main == o_main or self._close(main, o_main)
                    or self._close(main, o_full) or self._close(full, o_main)):
                return False
        if not author or not o_author or bool(ETHIOPIC.search(author)) != bool(ETHIOPIC.search(o_author)):
            return full == o_full  # nothing to compare the author with: be strict
        if main != o_main and _different_wording(text, o_text) and _different_wording(main_text, o_main_text):
            return False
        return _same_author(author, o_author)

    def _close(self, a: str, b: str) -> bool:
        if not a or not b or 2 * min(len(a), len(b)) / (len(a) + len(b)) < self.TITLE_MIN:
            return False
        return _ratio(a, b) >= self.TITLE_MIN
