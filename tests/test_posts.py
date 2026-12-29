import unittest

from src.posts import check, extras

TIKTOK = {"url": "https://www.tiktok.com/@aman_ytz/video/7697965454576389396", "source": "TikTok",
          "text": '"መጠበቅ" New Book By Author @Fanta-Emu i\'m so Excited to Read.📚✨ #newbook', "mentions": ["fanta_emu"]}
JAFER = {"url": "https://t.me/Jafbok/11503", "source": "Telegram", "mentions": [],
         "text": "«በጊዜ መካከል» — አዲሱ የእስከዳር ግርማይ መጽሐፍ በመጪው ቅዳሜ ለንባብ ይበቃል!"}


class CheckTest(unittest.TestCase):
    def test_caption_with_mention(self):
        row = check({"title": "«መጠበቅ»", "author": "@Fanta-Emu", "language": "am"}, TIKTOK)
        self.assertEqual((row["title"], row["author"], row["source"]), ("መጠበቅ", "Fanta Emu", "TikTok"))
        self.assertIsNotNone(check({"title": "መጠበቅ", "author": "fanta_emu"}, TIKTOK))

    def test_prose_post(self):
        row = check({"title": "በጊዜ መካከል", "author": "እስከዳር ግርማይ", "language": "am"}, JAFER)
        self.assertEqual((row["author"], row["url"]), ("እስከዳር ግርማይ", "https://t.me/Jafbok/11503"))

    def test_drops_what_the_post_does_not_say(self):
        self.assertIsNone(check({"title": "ናፍቆት", "author": "እስከዳር ግርማይ"}, JAFER))       # title not in post
        self.assertIsNone(check({"title": "በጊዜ መካከል", "author": "ሀዲስ ዓለማየሁ"}, JAFER))   # author not in post
        self.assertIsNone(check({"title": "በጊዜ መካከል", "author": ""}, JAFER))


if __name__ == "__main__":
    unittest.main()


class ExtrasTest(unittest.TestCase):
    POST = {"url": "https://t.me/Jafbok/11480", "source": "Telegram", "mentions": [],
            "text": "▪️ ርዕስ፦ ተመስገን\n▪️ የገጽ ብዛት፦ 541 ገጾች\n«Good to Great» ታህሳስ 22 ቀን 2019 ዓ.ም."}

    def test_keeps_what_the_post_gives(self):
        out = extras({"page_count": 541, "title_en": "Good to Great", "category": ["History", "Biography"],
                      "description": "  ስብስብ።  "}, self.POST)
        self.assertEqual(out, {"page_count": "541", "title_en": "Good to Great",
                               "category": "History|Biography", "description": "ስብስብ።"})

    def test_drops_what_the_post_doesnt_give(self):
        out = extras({"page_count": 320, "isbn": "9781234567897", "publisher": "Shama Books",
                      "title_en": "Thank You", "published_at": "2026"}, self.POST)
        self.assertEqual(out, {})
