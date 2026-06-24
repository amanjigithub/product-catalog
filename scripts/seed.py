#!/usr/bin/env python3
# scripts/seed.py
# ─────────────────────────────────────────────────────────────────────────────
# Generates 200,000 product rows and loads them into PostgreSQL.
#
# WHY A SEPARATE SCRIPT AND NOT AN API ENDPOINT?
#   Seeding is a one-time setup task, not a runtime feature.
#   We run it manually once, not on every API request.
#
# HOW TO RUN:
#   python scripts/seed.py
#
# WHAT MAKES IT FAST:
#   We use PostgreSQL's COPY command instead of individual INSERTs.
#   COPY loads data from a stream (like a CSV) directly into the table,
#   bypassing most of PostgreSQL's query parsing overhead.
#   Result: 200,000 rows in ~20-30 seconds instead of 15+ minutes.
# ─────────────────────────────────────────────────────────────────────────────

import csv          # built-in: for writing CSV format data
import io           # built-in: for in-memory file-like objects (no disk needed)
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Add project root to Python path so we can import app modules
# (Needed because we're running from scripts/ folder)
sys.path.append(str(Path(__file__).parent.parent))

import psycopg2          # direct PostgreSQL driver (not SQLAlchemy) — for COPY command
from dotenv import load_dotenv
from faker import Faker  # generates realistic fake text

load_dotenv()

# ── Configuration ─────────────────────────────────────────────────────────────
DATABASE_URL = os.getenv("DATABASE_URL")
TOTAL_PRODUCTS = 200_000       # Python allows underscores in numbers for readability
BATCH_SIZE = 50_000            # Generate in batches (memory-friendly)

# ── Categories ────────────────────────────────────────────────────────────────
# We define a fixed list so the category column has meaningful, repeated values.
# This makes category filtering realistic — many products per category.
CATEGORIES = [
    "Electronics",
    "Clothing",
    "Books",
    "Home & Garden",
    "Sports & Outdoors",
    "Toys & Games",
    "Automotive",
    "Health & Beauty",
    "Food & Grocery",
    "Pet Supplies",
]

# Faker generates realistic English-language fake data
# Seed(42) makes it deterministic — same fake data every run (optional)
fake = Faker()


# ── Helper Functions ──────────────────────────────────────────────────────────

def random_created_at() -> str:
    """
    Generate a random timestamp spread across the past 2 years.
    
    Why spread over 2 years?
      Realistic data has products added over time, not all at once.
      This gives us a nice distribution for testing pagination by date.
    
    Returns an ISO 8601 string because that's what psycopg2's COPY expects.
    """
    # timedelta(days=730) = 2 years worth of days
    # random.random() returns float 0.0 to 1.0
    # Multiplying: random point anywhere in the last 2 years
    delta = timedelta(
        seconds=random.randint(0, 730 * 24 * 60 * 60)  # any second in 2 years
    )
    dt = datetime.now(timezone.utc) - delta
    return dt.isoformat()


def random_price() -> float:
    """
    Generate a realistic price distribution.
    
    Real e-commerce has many cheap items and fewer expensive ones.
    We use weighted random selection to mimic that.
    """
    roll = random.random()   # float 0.0 to 1.0
    if roll < 0.40:
        # 40% chance: budget items $0.99 - $29.99
        return round(random.uniform(0.99, 29.99), 2)
    elif roll < 0.70:
        # 30% chance: mid-range $30 - $199.99
        return round(random.uniform(30.00, 199.99), 2)
    elif roll < 0.90:
        # 20% chance: premium $200 - $999.99
        return round(random.uniform(200.00, 999.99), 2)
    else:
        # 10% chance: luxury $1000 - $9999.99
        return round(random.uniform(1000.00, 9999.99), 2)


def random_product_name() -> str:
    """
    Generate a product-sounding name using Faker.
    
    fake.catch_phrase() returns business buzzword phrases like:
      "Synergistic local matrices"
      "Re-contextualized object-oriented throughput"
    
    These sound like real product names (tech company naming conventions).
    We cap at 255 chars to match our VARCHAR(255) column.
    """
    return fake.catch_phrase()[:255]


# ── Core Functions ────────────────────────────────────────────────────────────

def generate_csv_batch(count: int) -> io.StringIO:
    """
    Generate `count` product rows as a CSV in memory.
    
    WHY IN MEMORY (io.StringIO) INSTEAD OF A FILE ON DISK?
      - No disk I/O = faster
      - No cleanup needed (no temp files left around)
      - StringIO acts exactly like a file object but lives in RAM
    
    WHY CSV FORMAT?
      PostgreSQL's COPY command reads CSV natively.
      It's simple, fast, and column-order matches our table definition.
    
    Returns a StringIO object positioned at the start, ready to read.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    
    for _ in range(count):
        created_at = random_created_at()
        writer.writerow([
            str(uuid.uuid4()),          # id        — generate UUID in Python
            random_product_name(),      # name
            random.choice(CATEGORIES), # category  — pick randomly from our list
            random_price(),             # price
            created_at,                 # created_at
            created_at,                 # updated_at — same as created_at initially
        ])
    
    buffer.seek(0)   # rewind to start so COPY reads from beginning
    return buffer


def seed_database():
    """
    Main function: generates and loads all 200,000 products.
    
    Uses psycopg2 directly (not SQLAlchemy) because SQLAlchemy doesn't
    expose the COPY command — it's a psycopg2 feature.
    """
    if not DATABASE_URL:
        print("❌ ERROR: DATABASE_URL is not set.")
        print("   Create a .env file with your Neon connection string.")
        sys.exit(1)

    print(f"Connecting to database...")

    # psycopg2.connect() opens a direct connection to PostgreSQL
    # This is lower-level than SQLAlchemy — we're closer to the metal here
    try:
        conn = psycopg2.connect(DATABASE_URL)
    except Exception as e:
        print(f"❌ Could not connect to database: {e}")
        sys.exit(1)

    cur = conn.cursor()   # cursor = object to send SQL commands through

    # ── Check if already seeded ───────────────────────────────────────────────
    cur.execute("SELECT COUNT(*) FROM products")
    existing_count = cur.fetchone()[0]   # fetchone() gets one row, [0] gets first column

    if existing_count > 0:
        print(f"⚠️  Database already has {existing_count:,} products.")
        print("   Skipping seed to avoid duplicates.")
        print("   To re-seed: DELETE FROM products; in your database first.")
        cur.close()
        conn.close()
        return

    # ── Seed in batches ───────────────────────────────────────────────────────
    #
    # WHY BATCHES?
    # Generating all 200k rows at once uses ~100MB of RAM.
    # Batches of 50k use ~25MB — gentler on memory, and we can show progress.
    #
    total_inserted = 0
    batches = TOTAL_PRODUCTS // BATCH_SIZE   # 200,000 // 50,000 = 4 batches

    print(f"\nGenerating and loading {TOTAL_PRODUCTS:,} products in {batches} batches...")

    overall_start = datetime.now()

    for batch_num in range(1, batches + 1):
        batch_start = datetime.now()

        print(f"\n  Batch {batch_num}/{batches}: generating {BATCH_SIZE:,} rows...", end="", flush=True)

        # Generate this batch as CSV in memory
        csv_buffer = generate_csv_batch(BATCH_SIZE)

        gen_time = (datetime.now() - batch_start).total_seconds()
        print(f" done in {gen_time:.1f}s. Loading...", end="", flush=True)

        load_start = datetime.now()

        # COPY is the magic command:
        # "Read CSV data from this file-like object, load into products table"
        # Columns must match the CSV column order exactly.
        #
        # copy_expert() is the psycopg2 method for running COPY with a file object.
        # The SQL string is what psycopg2 sends to PostgreSQL.
        cur.copy_expert(
            """
            COPY products (id, name, category, price, created_at, updated_at)
            FROM STDIN
            WITH (FORMAT CSV, NULL 'NULL')
            """,
            csv_buffer,   # psycopg2 streams this buffer into PostgreSQL
        )

        # COMMIT saves this batch to the database permanently.
        # Without commit, changes exist only in your transaction (not yet saved).
        conn.commit()

        load_time = (datetime.now() - load_start).total_seconds()
        total_inserted += BATCH_SIZE

        print(f" done in {load_time:.1f}s | Total: {total_inserted:,}")

    # ── Verify ────────────────────────────────────────────────────────────────
    cur.execute("SELECT COUNT(*) FROM products")
    final_count = cur.fetchone()[0]

    cur.execute("SELECT MIN(created_at), MAX(created_at), ROUND(AVG(price)::numeric, 2) FROM products")
    stats = cur.fetchone()

    total_time = (datetime.now() - overall_start).total_seconds()

    print(f"\n{'='*55}")
    print(f"✅ Seed complete!")
    print(f"   Rows inserted : {final_count:,}")
    print(f"   Oldest product: {stats[0]}")
    print(f"   Newest product: {stats[1]}")
    print(f"   Average price : ${stats[2]}")
    print(f"   Total time    : {total_time:.1f}s")
    print(f"{'='*55}\n")

    # ── Cleanup ───────────────────────────────────────────────────────────────
    cur.close()
    conn.close()


# ── Run the script ────────────────────────────────────────────────────────────
#
# if __name__ == "__main__" means:
#   "Only run the code below if this file is executed directly."
#   "If it's imported by another file, don't run it."
#
# This is a Python convention to make files safe to import without side effects.
#
if __name__ == "__main__":
    seed_database()
