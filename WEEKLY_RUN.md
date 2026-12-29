# Weekly new-books run

Instructions for the unattended agent that Paseo starts every Monday. It finds books
announced in the past week, adds them, and opens a pull request for a person to review.
Never merge, never push to `main`, never message anyone.

## 1. Start from `main`

```bash
git fetch origin
git status --porcelain   # must print nothing; if it does, stop and report it
git checkout -B automation/new-books-$(date +%F) origin/main
```

Use `.venv/bin/python` for every Python command.

## 2. Find recent BookTok videos

Search the web for TikTok videos from the past two weeks that announce or review
Amharic, Ge'ez or Ethiopian books. Use `allowed_domains: ["tiktok.com"]` and several
queries, for example: `amharic books new book`, `አዲስ መጽሐፍ`, `#amharicbooks`,
`#መጽሐፍት`, `ethiopian booktok`. Keep only video URLs
(`https://www.tiktok.com/@user/video/123…`); skip tag, discover and profile pages.

## 3. Fetch the posts

```bash
.venv/bin/python -m src.posts fetch <video URL> <video URL> …
```

This writes `tmp/posts.json`: new posts from the bookstore Telegram channels (Jafer
Books, Fanos, Walia, Bakos, Addis Books, Arganon, Ethio Book Review) plus the video
captions, with each post's photos downloaded into `tmp/images/` (listed under `images`).
Posts already looked at in earlier weeks are left out.

## 4. Read every post and write down the books

Write `tmp/found_books.json`, a JSON list with one entry per book:

```json
[{"post": "https://t.me/Jafbok/11481", "title": "አቅል ግዛ", "author": "ተስፋዬ መኩሪያ", "language": "am",
  "image": "tmp/crops/t-me-Jafbok-11481-1-crop.jpg",
  "description": "በጉራጌ ምድር፣ በጉመር ወረዳ አበሱጃ ቀበሌ የሚጀምር ልቦለድ። …",
  "category": ["Fiction"]}]
```

Besides title, author and language, give whatever else the post tells you about the book;
these go into litloop's book page:

- `description`: 1–3 sentences about the book, in the post's language, taken from the post
  (its own sentences, shortened). Leave out the price, store addresses, phone numbers,
  signing-event times and "available at all branches". For a translation, end with the
  translator, as the post names them (`ትርጉም፦ …`). No description if the post says
  nothing about the book beyond its name.
- `title_en`: the English title, only when the post writes one (`"Good to Great"`).
- `page_count`, `isbn`, `publisher`: only when the post gives them (`የገጽ ብዛት፦ 541`).
- `published_at`: a Gregorian year (`"2026"`) only when the post gives one. Posts usually
  give Ethiopian-calendar dates (`ታህሳስ 22 ቀን 2019 ዓ.ም.`); don't use those.
- `category`: 1–3 English genres, from what the post says, using names already in
  `data/ethiopian_books.csv` (`Fiction`, `History`, `Biographies and Memoirs`, `Self Help`,
  `Philosophy`, `Politics`, `Business`, `Children's Books`, `Poetry`, `Religion` …).

Title, ISBN, page count, publisher and year are dropped unless they're written in the post.

- Copy the title and the author exactly as the post writes them, without quote marks or
  emoji. An author given as an @mention counts (`@Fanta-Emu`).
- Take a book only when the post itself gives both its title and its author. Do not fill
  either in from memory, from the account name, or from another post.
- For a translation, the author is the original author ("ጂም ኮሊንስ"), as the post writes it.
- Take Amharic and Ge'ez books (`"am"`, `"gez"`) and English books by Ethiopian authors
  (`"en"`). Skip foreign books sold in English, stationery, exam guides, events with no
  book named, and reposts of quotes.

- Cover: open each of the post's `images` and give the one where this book's front cover
  is the main subject and readable (a cover scan, a mockup, the book held up close).
  Leave `image` out when the photo is mostly people, an event poster, a shelf, or a
  different book.

- Then cut the cover out, so it looks like a scan rather than a photo. Draw a grid on the
  photo, read the four corners of the front cover off it, and crop:

  ```bash
  .venv/bin/python -m src.posts grid tmp/images/<file>      # writes tmp/grid/<file>.png
  .venv/bin/python -m src.posts crop tmp/images/<file> TLX,TLY TRX,TRY BRX,BRY BLX,BLY
  ```

  Open the crop (`tmp/crops/<file>-crop.jpg`). If background shows at an edge, move that
  corner in and crop again. If a finger or thumb covers part of it, grid the crop, and
  crop again with `--erase X,Y,W,H` (a box in the crop's pixels) to paint it out. When
  the crop looks like a clean, straight cover, give it as `image`; if you can't get it
  clean, give no `image`.

## 5. Add them

```bash
.venv/bin/python -m src.posts add tmp/found_books.json
.venv/bin/python main.py --sources posts --append --no-enrich
```

`add` drops any book whose title or author isn't in its post, and prints what it drops.
`main.py` skips books already in `data/ethiopian_books.csv`.

## 6. Open the pull request

If `git diff --stat data/ethiopian_books.csv` shows no change, stop: report "no new
books" and leave the branch unpushed. Otherwise:

```bash
git add data/ethiopian_books.csv data/post_books.csv data/posts_seen.csv data/covers
git commit -m "data: add books from this week's posts"
git push -u origin HEAD
gh pr create --base main --title "New books from posts ($(date +%F))" --body "…"
```

If `gh` isn't signed in, report the "Create a pull request" link that `git push`
printed instead. In the body, list each new book (and whether it has a cover) as `title / author`, with its post link, and the books
`add` dropped. End with the PR link as your final message.
