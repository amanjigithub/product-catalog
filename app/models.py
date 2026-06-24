# app/models.py
# ─────────────────────────────────────────────────────────────────────────────
# This file defines our database TABLE as a Python class.
#
# SQLAlchemy reads this class and can:
#   1. CREATE the actual table in PostgreSQL (Base.metadata.create_all)
#   2. Map query results back to instances of this class
#
# The class IS the table. Each attribute IS a column.
# ─────────────────────────────────────────────────────────────────────────────

import uuid                         # Python's built-in UUID generator
from datetime import datetime, timezone

from sqlalchemy import String, Numeric, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID   # PostgreSQL-specific UUID type
from sqlalchemy.orm import Mapped, mapped_column  # SQLAlchemy 2.0 style
from sqlalchemy.sql import func                   # SQL functions like NOW()

# Import our Base from database.py — our model inherits from it
from app.database import Base


class Product(Base):
    # ── Table name ──────────────────────────────────────────────────────────
    # This tells SQLAlchemy what to name the table in PostgreSQL.
    # Without this, SQLAlchemy uses the class name (lowercase) by default.
    __tablename__ = "products"

    # ── Columns ─────────────────────────────────────────────────────────────
    #
    # SQLAlchemy 2.0 uses "Mapped[type]" syntax — this is type-safe and modern.
    # mapped_column() defines the actual SQL column properties.
    #
    # Syntax: column_name: Mapped[python_type] = mapped_column(SQL options...)

    # PRIMARY KEY — uniquely identifies each row
    # UUID instead of integer because:
    #   - Can be generated without asking the DB (important for bulk inserts)
    #   - No sequential patterns that could be guessed/scraped
    #   - Standard in modern APIs
    #
    # default=uuid.uuid4: Python generates a UUID when you create a Product object
    # server_default=func.gen_random_uuid(): PostgreSQL generates it at INSERT time
    # We use default= (Python-side) so the ORM knows the ID before inserting
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),    # as_uuid=True means Python gets it as uuid.UUID object, not string
        primary_key=True,
        default=uuid.uuid4,    # auto-generate when creating Product() in Python
    )

    # VARCHAR(255) — variable-length string, max 255 chars
    # nullable=False means the DB will REJECT any INSERT that doesn't include a name
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # VARCHAR(100) — category like "Electronics", "Clothing", etc.
    category: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # NUMERIC(10, 2) — exact decimal number
    # 10 = total digits, 2 = digits after decimal
    # Example: 9999.99 is valid, 10000.00 is too many digits
    # WHY NUMERIC NOT FLOAT?
    #   float(0.1) + float(0.2) = 0.30000000000000004  (floating point imprecision)
    #   NUMERIC stores exact decimal values — critical for money!
    price: Mapped[float] = mapped_column(
        Numeric(10, 2),
        nullable=False,
    )

    # TIMESTAMPTZ — timestamp WITH timezone
    # Always use TIMESTAMPTZ not TIMESTAMP for production apps.
    # TIMESTAMPTZ stores UTC internally, PostgreSQL converts to any timezone on read.
    # TIMESTAMP has no timezone = confusion when servers move regions.
    #
    # server_default=func.now(): PostgreSQL sets this automatically on INSERT
    # We don't need to pass created_at when creating a Product — DB handles it
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),  # SQL: DEFAULT NOW()
        nullable=False,
    )

    # updated_at: set on INSERT (same as created_at), updated on every UPDATE
    # onupdate=func.now(): SQLAlchemy automatically sets this when you call db.commit()
    # after modifying a Product object
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),   # SQL: DEFAULT NOW()
        onupdate=func.now(),         # auto-update on every row update
        nullable=False,
    )

    # ── Indexes ─────────────────────────────────────────────────────────────
    #
    # Indexes go in __table_args__ as a tuple.
    # They're defined AFTER all columns because they reference the columns above.
    #
    # Without indexes, every query scans all 200,000 rows.
    # With indexes, PostgreSQL jumps directly to relevant rows.
    __table_args__ = (

        # Index 1: For browsing ALL products newest-first (no category filter)
        # Supports: SELECT ... ORDER BY created_at DESC, id DESC LIMIT 20
        #
        # We index both created_at AND id because:
        #   - Many products can share the same created_at (bulk inserts)
        #   - id as tiebreaker makes the order deterministic (predictable)
        Index(
            "idx_products_created_at_id",   # index name (must be unique in DB)
            created_at.desc(),              # sort newest first
            id.desc(),                      # tiebreaker
        ),

        # Index 2: For browsing by CATEGORY newest-first
        # Supports: SELECT ... WHERE category = 'X' ORDER BY created_at DESC, id DESC LIMIT 20
        #
        # WHY category FIRST in the index?
        # The index is sorted: Electronics rows, then Clothing rows, then Books rows...
        # PostgreSQL jumps to "Electronics section" and reads 20 rows. Never touches others.
        # If category were last, the index couldn't be used for WHERE category = 'X'.
        Index(
            "idx_products_category_created_at_id",
            category,            # filter column first
            created_at.desc(),   # then sort
            id.desc(),           # tiebreaker
        ),
    )

    # ── String representation ────────────────────────────────────────────────
    # Makes print(product) show something useful during debugging
    def __repr__(self) -> str:
        return f"<Product id={self.id} name='{self.name}' category='{self.category}'>"
