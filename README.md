# Ethiopian Book Scraper

Collect data on Ethiopian books from multiple online sources and unify them into a single CSV format compatible with standard database schemas.

## Features

- **Multiple Sources**: Scrapes data from:
  - [Goodreads](https://www.goodreads.com/list/show/89548.Best_Amharic_Books) (Best Amharic Books list)
  - [EthioBookReview](https://www.ethiobookreview.com)
  - [Mereb](https://www.mereb.shop) (Books Category via Algolia API)
  - [HahuBooks](https://www.hahubooks.com)
  - [GebeyaAddis](https://www.gebeyaaddis.com)
  - [SodereStore](https://soderestore.com)
  - [Open Library](https://openlibrary.org/search?q=language%3Aamh) (Amharic works, mostly Library of Congress records, plus the Ge'ez books picked by hand in `data/geez_openlibrary_books.csv`)
  - [BookSite Ethiopia](https://www.booksiteethiopia.com/product-category/amharic-books/) (Amharic Books category)
  - [Ge'ez Frontier Foundation eBook archive](https://github.com/geezorg/ebooks) (titles read from the books' title pages, in `data/geez_frontier_books.csv`)
  - New-book posts in bookstore Telegram channels (e.g. Jafer Books) and TikTok BookTok captions, read weekly by a Paseo agent (`WEEKLY_RUN.md`, `src/posts.py`); kept in `data/post_books.csv`, with every post looked at listed in `data/posts_seen.csv`
  - Public Telegram channels of Ethiopian bookstores and book-review/sharing channels (see `CHANNELS` in `src/scrapers/telegram.py`)
- **Data Enrichment**: Integrates with **Google Books API** to fill missing details like ISBN, page counts, publisher, and publication dates.
- **Romanization**: Automatically generates Latin-character phonetic versions (transliteration) of Amharic titles and authors using the `abyssinica` library.
- **Amharic Script Normalization**: Automatically detects English/Latin author names and converts them to Amharic script using the `fidel` library to ensure consistency across the dataset.
- **Library of Congress Romanization → Fidel**: Library catalogues store Amharic titles romanized (`Ṭequr dam`); `src/amharic_text.py` converts them back to Ethiopic script (`ጥቁር ደም`) and keeps the original in `title_romanized` / `author_romanized`.
- **Telegram Extraction**: Pulls title/author/pages/genre/year from labeled posts (`ርዕስ፦ … ደራሲ፦ …`), PDF file names (`ርዕስ_በደራሲ.pdf`) and quoted titles in prose. Names from file names and prose are only accepted when they match an author already collected from the other sources. Channels that share PDFs contribute metadata only; their posts are never linked (`url` is left blank).
- **Category Extraction**: Extracts book categories and genres from all sources where available.
- **Unified Data Model**: Standardizes fields across different sources.
- **Deduplication**: `DuplicateIndex` (`src/amharic_text.py`) skips a book already collected under a spelling variant, with or without its subtitle, or with the author spelled differently. Different volumes are kept. Duplicates it can't recognise are listed in `data/known_duplicates.csv` and never added. Run its tests with `python3 -m unittest discover -s tests`.
- **Filtering**: Ability to exclude books by specific authors.

## Project Structure

```text
.
├── data/                   # Scraped data artifacts (CSV)
├── src/
│   ├── models.py           # Book data model
│   ├── enrichment.py       # Google Books API integration
│   ├── amharic_text.py     # LC romanization → fidel, variant-aware matching
│   └── scrapers/           # Source-specific scraper implementations
│       ├── base_scraper.py # Abstract base class
│       ├── goodreads.py    # Goodreads implementation
│       ├── mereb.py        # Mereb implementation
│       ├── ethiobookreview.py # EthioBookReview implementation
│       ├── hahubooks.py    # HahuBooks implementation
│       ├── gebeyaaddis.py  # GebeyaAddis implementation
│       ├── soderestore.py  # SodereStore implementation
│       ├── openlibrary.py  # Open Library implementation
│       ├── booksiteethiopia.py # BookSite Ethiopia implementation
│       ├── geezfrontier.py # Ge'ez Frontier archive list
│       ├── posts.py        # Books read off new-book posts (data/post_books.csv)
│       └── telegram.py     # Telegram channels implementation
├── main.py                 # Orchestration script
└── .venv/                  # Python virtual environment
```

## Data Schema

The generated CSV (`data/ethiopian_books.csv`) follows this structure:

| Column | Type | Description |
| :--- | :--- | :--- |
| `title` | String | Title of the book (Primary, usually Amharic) |
| `title_en` | String | English title (if available) |
| `title_romanized` | String | Phonetic Latin version of the title |
| `author` | String | Author name (Normalized to Amharic script) |
| `author_romanized` | String | Phonetic Latin version of the author name |
| `description` | Text | Book synopsis (cleaned of newlines) |
| `published_at` | Date | Normalized date (`YYYY-MM-DD`) |
| `language` | String | Language code (default: `am`) |
| `page_count` | Integer | Number of pages (enriched via Google Books) |
| `cover_image` | String | URL to the book cover image |
| `publisher` | String | Name of the publisher |
| `isbn` | String | ISBN-13 or ISBN-10 |
| `source` | String | The origin of the data (e.g., Mereb) |
| `url` | String | Source URL for the specific book |
| `category` | String | Pipe-separated list of categories/genres (e.g., `Fiction|Romance`) |

## Installation

1. **Clone the repository**:
   ```bash
   git clone <repository-url>
   cd book-scraping
   ```

2. **Set up virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install requests beautifulsoup4 abyssinica fidel
   pip install pillow numpy opencv-python-headless  # only for cropping covers (src/posts.py)
   ```

## Usage

To run the full scraping process:

```bash
python3 main.py
```

Run only some sources, or add new books to the existing CSV instead of rebuilding it:

```bash
# Only the listed sources; keep existing rows in data/ethiopian_books.csv and append new books
python3 main.py --sources openlibrary,booksite,telegram --append

# Skip Google Books enrichment (e.g. without an API key the daily quota runs out quickly)
python3 main.py --no-enrich
```

### Configuration
You can adjust settings directly in `main.py`:

- **Scraping Limits**: Modify `LIMIT_PER_SOURCE` to control how many books to fetch from each site.
- **Author Exclusion**: Add regex patterns to the `EXCLUDE_AUTHORS` list to skip specific authors.

```python
# main.py
LIMIT_PER_SOURCE = 100
EXCLUDE_AUTHORS = [
    r"Author Name",
]
```

## License
MIT