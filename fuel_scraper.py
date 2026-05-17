import sqlite3
import re
import requests
import pdfplumber
from bs4 import BeautifulSoup
from datetime import datetime
from urllib.parse import urljoin
from io import BytesIO

DB_NAME = "fuel_prices.db"
DECISIONS_URL = "https://erc.org.mk/page.aspx?id=392"


def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS fuel_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fuel_type TEXT NOT NULL,
            price REAL NOT NULL,
            unit TEXT,
            effective_date TEXT,
            source_url TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


def find_latest_fuel_pdf():
    response = requests.get(
        DECISIONS_URL, timeout=20, headers={"User-Agent": "Mozilla/5.0"}
    )
    response.raise_for_status()

    html = response.text

    # Debug: save ERC page HTML so we can inspect it if needed
    with open("debug_erc_page.html", "w", encoding="utf-8") as file:
        file.write(html)

    # Find direct PDF links anywhere in the HTML
    pdf_links = re.findall(r'["\']([^"\']+\.pdf[^"\']*)["\']', html, re.IGNORECASE)

    possible_links = []

    for href in pdf_links:
        full_url = urljoin(DECISIONS_URL, href)
        text = full_url.lower()

        if "odluka" in text and "ceni" in text and "nd" in text:
            possible_links.append(full_url)

    print("PDF links found:")
    for link in possible_links:
        print(link)

    if possible_links:
        return possible_links[0]

    # Emergency fallback: latest known pattern from ERC search results
    fallback_url = (
        "https://www.erc.org.mk/odluki/2026.05.11-Odluka%20za%20ceni%20na%20ND.pdf"
    )
    print("Using fallback PDF:")
    print(fallback_url)

    return fallback_url


def extract_pdf_text(pdf_url):
    response = requests.get(pdf_url, timeout=30)
    response.raise_for_status()

    full_text = ""

    with pdfplumber.open(BytesIO(response.content)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                full_text += page_text + "\n"

    return full_text


def clean_price(value):
    value = value.replace(",", ".")
    return float(value)


def find_price(text, patterns):
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if match:
            return clean_price(match.group(1))
    return None


def extract_effective_date(text):
    match = re.search(r"од\s+00:01\s+часот\s+на\s+(\d{2}\.\d{2}\.\d{4})", text)
    if match:
        return match.group(1)

    match = re.search(r"(\d{2}\.\d{2}\.\d{4})", text)
    if match:
        return match.group(1)

    return None


def parse_prices(text, source_url):
    fuels = {
        "EUROSUPER_BS_95": {
            "unit": "ден/лит",
            "patterns": [
                r"ЕУРОСУПЕР\s*БС[-\s]*95.*?изнесува\s*(\d+[,.]\d+)",
                r"ЕУРОСУПЕР\s*БС[-\s]*95.*?(\d+[,.]\d+)\s*ден/лит",
            ],
        },
        "EUROSUPER_BS_98": {
            "unit": "ден/лит",
            "patterns": [
                r"ЕУРОСУПЕР\s*БС[-\s]*98.*?изнесува\s*(\d+[,.]\d+)",
                r"ЕУРОСУПЕР\s*БС[-\s]*98.*?(\d+[,.]\d+)\s*ден/лит",
            ],
        },
        "EURODIESEL": {
            "unit": "ден/лит",
            "patterns": [
                r"ЕУРОДИЗЕЛ\s*\(Д-Е\s*V\).*?изнесува\s*(\d+[,.]\d+)",
                r"ЕУРОДИЗЕЛ.*?(\d+[,.]\d+)\s*ден/лит",
            ],
        },
        "EL_1": {
            "unit": "ден/лит",
            "patterns": [
                r"Екстра\s+лесното\s+масло.*?\(ЕЛ-1\).*?изнесува\s*(\d+[,.]\d+)",
                r"ЕЛ-1.*?(\d+[,.]\d+)\s*ден/лит",
            ],
        },
        "MAZUT_M1": {
            "unit": "ден/кг",
            "patterns": [
                r"Мазутот\s+М-1.*?изнесува\s*(\d+[,.]\d+)",
                r"МАЗУТ.*?(\d+[,.]\d+)\s*ден/кг",
            ],
        },
    }

    effective_date = extract_effective_date(text)
    results = []

    for fuel_type, info in fuels.items():
        price = find_price(text, info["patterns"])

        if price is not None:
            results.append(
                {
                    "fuel_type": fuel_type,
                    "price": price,
                    "unit": info["unit"],
                    "effective_date": effective_date,
                    "source_url": source_url,
                }
            )

    return results


def save_prices(prices):
    if not prices:
        print("No prices found.")
        return

    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS fuel_price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fuel_type TEXT NOT NULL,
            old_price REAL,
            new_price REAL NOT NULL,
            unit TEXT,
            effective_date TEXT,
            source_url TEXT,
            changed_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    changes = []

    for item in prices:
        fuel_type = item["fuel_type"]
        new_price = item["price"]

        cur.execute(
            """
            SELECT price FROM fuel_prices
            WHERE fuel_type = ?
            ORDER BY id DESC
            LIMIT 1
        """,
            (fuel_type,),
        )

        old_row = cur.fetchone()
        old_price = old_row[0] if old_row else None

        if old_price is None or old_price != new_price:
            changes.append(
                {"fuel_type": fuel_type, "old_price": old_price, "new_price": new_price}
            )

            cur.execute(
                """
                INSERT INTO fuel_price_history
                (fuel_type, old_price, new_price, unit, effective_date, source_url, changed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    fuel_type,
                    old_price,
                    new_price,
                    item["unit"],
                    item["effective_date"],
                    item["source_url"],
                    datetime.now().isoformat(),
                ),
            )

    if changes:
        cur.execute("DELETE FROM fuel_prices")

        for item in prices:
            cur.execute(
                """
                INSERT INTO fuel_prices
                (fuel_type, price, unit, effective_date, source_url, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                (
                    item["fuel_type"],
                    item["price"],
                    item["unit"],
                    item["effective_date"],
                    item["source_url"],
                    datetime.now().isoformat(),
                ),
            )

        print("Fuel prices changed:")
        for change in changes:
            print(change)

    else:
        print("No fuel price changes detected.")

    conn.commit()
    conn.close()


def run_scraper():
    init_db()

    pdf_url = find_latest_fuel_pdf()

    if not pdf_url:
        print("No fuel PDF found.")
        return

    print("Latest PDF found:")
    print(pdf_url)

    text = extract_pdf_text(pdf_url)

    # Debug file, useful if parsing fails
    with open("debug_pdf_text.txt", "w", encoding="utf-8") as file:
        file.write(text)

    prices = parse_prices(text, pdf_url)

    print("Extracted prices:")
    print(prices)

    save_prices(prices)


if __name__ == "__main__":
    run_scraper()
