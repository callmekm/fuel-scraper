from flask import Flask, jsonify
import sqlite3
from fuel_scraper import run_scraper, init_db

DB_NAME = "fuel_prices.db"

app = Flask(__name__)


def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


@app.route("/")
def home():
    return jsonify({"message": "Moja Strumica Fuel Price API is running"})


@app.route("/api/fuel-prices")
def get_fuel_prices():
    init_db()

    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM fuel_prices").fetchall()
    conn.close()

    prices = {}

    for row in rows:
        prices[row["fuel_type"]] = {
            "price": row["price"],
            "unit": row["unit"],
            "effective_date": row["effective_date"],
        }

    return jsonify({"source": "ERC North Macedonia", "prices": prices})


@app.route("/api/fuel-prices/update", methods=["POST"])
def update_fuel_prices():
    run_scraper()

    return jsonify({"message": "Fuel prices updated successfully"})


if __name__ == "__main__":
    init_db()
    app.run(debug=True)


@app.route("/api/fuel-prices/history")
def get_fuel_price_history():
    init_db()

    conn = get_db_connection()
    rows = conn.execute("""
        SELECT * FROM fuel_price_history
        ORDER BY changed_at DESC
        LIMIT 50
    """).fetchall()
    conn.close()

    history = []

    for row in rows:
        history.append(
            {
                "fuel_type": row["fuel_type"],
                "old_price": row["old_price"],
                "new_price": row["new_price"],
                "unit": row["unit"],
                "effective_date": row["effective_date"],
                "source_url": row["source_url"],
                "changed_at": row["changed_at"],
            }
        )

    return jsonify({"history": history})
