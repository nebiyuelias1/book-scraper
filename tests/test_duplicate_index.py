import unittest

from src.amharic_text import DuplicateIndex


class DuplicateIndexTest(unittest.TestCase):
    def assert_pair(self, duplicate, a, b):
        for first, second in ((a, b), (b, a)):
            index = DuplicateIndex()
            index.add(*first)
            self.assertEqual(duplicate, index.find(*second) is not None, (first, second))

    def test_same_book(self):
        for a, b in [
            (("እንቅልፍ እና ዕድሜ", "በዕውቀቱ ስዩም"), ("እንቅልፍና ዕድሜ", "በዕውቀቱ ስዩም")),
            (("ኑ! ሀገሬን እናዋልዳት እና ሌሎች", "ዳንኤል ክብረት"), ("ኑ! ሀገሬን እናዋልዳት", "ዳንኤል ክብረት")),
            (("ዳና- ሲድኒ ሸልደን", "አ.ሠ.ተ"), ("ዳና", "አ.ሠ.ተ")),
            (("ብቃት", "አሸናፊ ንጉሤ"), ("ብቃት!", "ንጉሤ አሸናፊ")),
            (("ኢሕአፓ እና ስፖርት (ክፍል 3)", "ገነነ መኩሪአ (ሊብሮ)"), ("ኢህአፓ እና ስፖርት -3", "ገነነ መኩሪያ ( ሊብሮ)")),
        ]:
            self.assert_pair(True, a, b)

    def test_different_books(self):
        for a, b in [
            (("ኢትዮጵያ", "ይኩኖአምላክ ታምሩ"), ("ኢትዮጵያ", "መለስ ዜናዊ")),
            (("ኢትዮጵያ - አክሱም", "አሰፋ እንደሻው"), ("ኢትዮጵያ -- ዛሬና ነገ", "አሰፋ እንደሻው")),
            (("ባህረ ቀመር", "መ. ይትባረክ ገሠሠ"), ("ባህረ ቀመር ሁለተኛ", "መ. ይትባረክ ገሠሠ")),
            (("የፍልስፍና ትምህርት፡ ፩ኛ መጽሐፍ", "የማነ ገብረ ማርያም"), ("የፍልስፍና ትምህርት. 2ኛ መጽሐፍ", "የማነ ገብረ ማርያም")),
            (("ፍልስምና ፬", "ቴዎድሮስ ተ/አረጋይ"), ("ፍልስምና 6", "ቴዎድሮስ ተ/አረጋይ")),
            (("የዓረቦችና የእስራኤል የ17ቱ ቀን ጦርነት", "ማሞ ውድነህ"), ("የአረቦችና የእስራኤል የ6ቱ ቀን ጦርነት", "ማሞ ውድነህ")),
            (("አጤ ምኒልክ በሀገር ውስጥ የተጻጻፏቸው ደብዳቤዎች", "ጳውሎስ ኞኞ"),
             ("አጤ ምኒልክ በውጭ ሀገራት የተጻጻፏቸው ደብዳቤዎች", "ጳውሎስ ኞኞ")),
        ]:
            self.assert_pair(False, a, b)


if __name__ == "__main__":
    unittest.main()
