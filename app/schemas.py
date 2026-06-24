# app/schemas.py
# ─────────────────────────────────────────────────────────────────────────────
# WHAT ARE SCHEMAS?
#
# In our app we have TWO different representations of a "product":
#
#   1. models.Product (SQLAlchemy) — represents a ROW in the database
#      It knows about columns, relationships, SQL types.
#
#   2. schemas.ProductOut (Pydantic) — represents what the API RETURNS as JSON
#      It knows about JSON types, validation, serialization.
#
# Why keep them separate?
#   - Your DB model might have internal fields you never want to expose in the API
#   - Your API response might combine fields from multiple tables
#   - Different endpoints might return different shapes of the same data
#   - Pydantic validates AND serializes; SQLAlchemy does neither
#
# The flow is:
#   DB row → SQLAlchemy model → Pydantic schema → JSON response
# ─────────────────────────────────────────────────────────────────────────────

import uuid
from datetime import datetime
from typing import Optional        # for fields that might be None

from pydantic import BaseModel, Field, ConfigDict


# ── ProductOut — what a single product looks like in API responses ────────────
class ProductOut(BaseModel):
    # model_config tells Pydantic how to work with SQLAlchemy objects
    #
    # from_attributes=True (previously called orm_mode=True in Pydantic v1):
    # Normally Pydantic reads from dicts. Our SQLAlchemy objects aren't dicts —
    # they're Python objects where you do product.name not product["name"].
    # from_attributes=True tells Pydantic to use attribute access (product.name)
    # instead of dict access (product["name"]).
    # Without this, converting a SQLAlchemy object to Pydantic would crash.
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID          # UUID type — Pydantic serializes it as "550e8400-..."
    name: str
    category: str
    price: float           # Pydantic converts NUMERIC to float for JSON
    created_at: datetime   # Pydantic serializes datetime as ISO 8601 string
    updated_at: datetime   # e.g. "2024-03-15T10:30:00Z"


# ── PaginationInfo — the pagination metadata in every list response ────────────
class PaginationInfo(BaseModel):
    limit: int                      # how many items per page was requested
    has_more: bool                  # are there more pages after this one?
    next_cursor: Optional[str]      # the cursor to pass for the next page
                                    # None if this is the last page


# ── ProductListResponse — the full response for GET /products ─────────────────
#
# We wrap the list in an object (not return a raw list) because:
#   1. We need to include pagination metadata alongside the items
#   2. A bare JSON array [] has security issues in some older contexts
#   3. Easier to add new top-level fields later
class ProductListResponse(BaseModel):
    data: list[ProductOut]          # the actual products
    pagination: PaginationInfo      # cursor info for next page
    meta: dict                      # extra info like active filters

    # Example response shape:
    # {
    #   "data": [
    #     { "id": "...", "name": "...", "category": "Electronics", ... },
    #     { "id": "...", "name": "...", "category": "Electronics", ... }
    #   ],
    #   "pagination": {
    #     "limit": 20,
    #     "has_more": true,
    #     "next_cursor": "eyJjcmVhdGVkX2F0IjogI..."
    #   },
    #   "meta": {
    #     "category_filter": "Electronics"
    #   }
    # }


# ── CategoryOut — one category item in GET /categories response ───────────────
class CategoryOut(BaseModel):
    name: str
    count: int       # how many products are in this category


# ── CategoryListResponse — full response for GET /categories ──────────────────
class CategoryListResponse(BaseModel):
    data: list[CategoryOut]
    total: int          # total number of distinct categories


# ── HealthResponse — response for GET /health ─────────────────────────────────
class HealthResponse(BaseModel):
    status: str         # "ok" or "error"
    database: str       # "connected" or "disconnected"
