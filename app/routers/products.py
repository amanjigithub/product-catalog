# app/routers/products.py
# ─────────────────────────────────────────────────────────────────────────────
# This file defines all the URL routes (endpoints) for products.
#
# "Router" = a group of related endpoints that can be plugged into the main app.
# We put products in their own file to keep main.py clean.
# Later you could add more routers: orders.py, users.py, etc.
# ─────────────────────────────────────────────────────────────────────────────

import base64           # for encoding/decoding cursors as URL-safe strings
import json             # for turning cursor data into a string and back
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Product
from app.schemas import (
    CategoryListResponse,
    CategoryOut,
    ProductListResponse,
    ProductOut,
    PaginationInfo,
)

# ── Create a Router ──────────────────────────────────────────────────────────
#
# APIRouter is like a mini-FastAPI app.
# We group all /products routes here, then register this router in main.py.
#
# prefix="/products": all routes in this router automatically start with /products
#   @router.get("/")      → actually responds to GET /products
#   @router.get("/{id}")  → actually responds to GET /products/{id}
#
# tags=["products"]: groups these endpoints together in the Swagger UI (/docs)
router = APIRouter(prefix="/products", tags=["products"])


# ═══════════════════════════════════════════════════════════════════════════════
# CURSOR ENCODING & DECODING
# ═══════════════════════════════════════════════════════════════════════════════
#
# A cursor encodes the position of the LAST item on the current page.
# The next page query says: "give me everything AFTER this position".
#
# Our cursor contains two values:
#   - created_at: the timestamp of the last item (ISO format string)
#   - id: the UUID of the last item
#
# We Base64-encode it to make it:
#   1. URL-safe (no special characters like + = / that need escaping)
#   2. Opaque to clients (they can't manually craft cursors)
#
# Raw cursor data:   {"created_at": "2024-03-15T10:30:00+00:00", "id": "uuid-..."}
# After JSON:        '{"created_at": "2024-03-15T10:30:00+00:00", "id": "uuid-..."}'
# After Base64:      "eyJjcmVhdGVkX2F0IjogIjIwMjQtMDMtMTVUMTA..."
# ─────────────────────────────────────────────────────────────────────────────

def encode_cursor(created_at: datetime, product_id: str) -> str:
    """
    Turn a (created_at, id) pair into a URL-safe cursor string.
    
    Called when building the response — we encode the last item's position.
    """
    # Step 1: Build a dict with the two pieces of position info
    cursor_data = {
        "created_at": created_at.isoformat(),   # datetime → "2024-03-15T10:30:00+00:00"
        "id": str(product_id),                   # UUID → "550e8400-..."
    }
    
    # Step 2: JSON encode the dict to a string
    # json.dumps converts Python dict → JSON string
    json_str = json.dumps(cursor_data)
    # Result: '{"created_at": "2024-03-15T10:30:00+00:00", "id": "550e8400-..."}'
    
    # Step 3: Base64 encode the string
    # .encode() converts Python string → bytes (required by base64)
    # base64.b64encode() → URL-safe bytes
    # .decode() converts bytes → Python string for the response
    encoded = base64.urlsafe_b64encode(json_str.encode()).decode()
    return encoded


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """
    Turn a cursor string back into a (created_at, id) pair.
    
    Called when a client sends a cursor to get the next page.
    Returns a tuple: (datetime, str)
    
    Raises ValueError if the cursor is malformed.
    """
    try:
        # Step 1: Base64 decode the string back to JSON
        # .encode() → bytes, base64.urlsafe_b64decode() → bytes, .decode() → string
        json_str = base64.urlsafe_b64decode(cursor.encode()).decode()
        
        # Step 2: Parse the JSON string back to a dict
        data = json.loads(json_str)
        
        # Step 3: Extract and convert the values
        created_at = datetime.fromisoformat(data["created_at"])
        
        # Ensure timezone-aware (PostgreSQL returns timezone-aware datetimes)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        
        product_id = data["id"]
        
        return created_at, product_id
        
    except Exception:
        # If ANYTHING goes wrong (bad base64, missing key, wrong format),
        # raise a ValueError — the route will catch this and return 400 Bad Request
        raise ValueError("Invalid cursor format")


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTE 1: GET /products  — list products with pagination
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/",                              # URL: /products/ (router prefix adds /products)
    response_model=ProductListResponse,  # Pydantic validates & documents the response shape
    summary="List products",          # shown in Swagger UI
    description="Browse products newest-first with cursor-based pagination. "
                "Optionally filter by category.",
)
async def list_products(
    # ── Query Parameters ─────────────────────────────────────────────────────
    # These become URL parameters: /products?category=Electronics&limit=20&cursor=xxx
    #
    # FastAPI reads the function signature and:
    #   1. Automatically parses them from the URL
    #   2. Validates their types
    #   3. Documents them in Swagger UI
    #
    # Query(...) adds extra validation and documentation
    category: Optional[str] = Query(
        default=None,
        description="Filter by category name (e.g. 'Electronics')",
        example="Electronics",
    ),
    cursor: Optional[str] = Query(
        default=None,
        description="Pagination cursor from previous response's next_cursor field",
    ),
    limit: int = Query(
        default=20,
        ge=1,            # ge = "greater than or equal to": minimum value is 1
        le=100,          # le = "less than or equal to": maximum value is 100
        description="Number of products per page (1-100)",
    ),
    # ── Dependency Injection ──────────────────────────────────────────────────
    # Depends(get_db) tells FastAPI: "call get_db() and pass the result as db"
    # get_db() creates a session, yields it here, then closes it after we return
    db: Session = Depends(get_db),
) -> ProductListResponse:

    # ── Decode cursor (if provided) ───────────────────────────────────────────
    cursor_created_at: Optional[datetime] = None
    cursor_id: Optional[str] = None

    if cursor:
        try:
            cursor_created_at, cursor_id = decode_cursor(cursor)
        except ValueError:
            # HTTPException is FastAPI's way to return error responses
            # status_code=400: "Bad Request" — the client sent invalid data
            raise HTTPException(status_code=400, detail="Invalid cursor format")

    # ── Build the SQL query ───────────────────────────────────────────────────
    #
    # We use SQLAlchemy's text() for raw SQL because our cursor WHERE clause
    # is complex enough that raw SQL is clearer than the ORM equivalent.
    #
    # The query has two forms:
    #   A) No cursor (first page):  just filter by category + order + limit
    #   B) With cursor (next pages): add WHERE clause to "start after" the cursor
    #
    # WHY LIMIT limit+1?
    # We fetch ONE MORE than requested. If we get 21 results when limit=20,
    # there IS a next page. We return only 20 to the client, but now we know
    # has_more=True without doing a separate COUNT(*) query.
    # ─────────────────────────────────────────────────────────────────────────

    # We build the query in parts for readability
    params: dict = {"limit": limit + 1}   # fetch limit+1 (the "+1 trick")

    # BASE QUERY: common SELECT and ORDER BY for both cases
    base_select = """
        SELECT id, name, category, price, created_at, updated_at
        FROM products
    """

    order_and_limit = """
        ORDER BY created_at DESC, id DESC
        LIMIT :limit
    """

    if cursor_created_at is None:
        # ── CASE A: First page (no cursor) ────────────────────────────────
        if category:
            # Filter by category, no cursor condition
            sql = base_select + """
                WHERE category = :category
            """ + order_and_limit
            params["category"] = category
        else:
            # No filter, no cursor — simplest query
            sql = base_select + order_and_limit

    else:
        # ── CASE B: Subsequent pages (cursor provided) ─────────────────────
        #
        # THE CURSOR CONDITION — this is the heart of cursor pagination:
        #
        # WHERE (created_at < :cursor_created_at)
        #    OR (created_at = :cursor_created_at AND id < :cursor_id)
        #
        # In plain English: "give me rows that come AFTER the cursor item
        # in our sort order (created_at DESC, id DESC)"
        #
        # Why two conditions with OR?
        #
        # If we only had:  WHERE created_at < :cursor_created_at
        #   Problem: products inserted in the same millisecond are ALL excluded!
        #   If last item has created_at=T, and 5 products share that same T,
        #   we'd skip all of them in subsequent pages.
        #
        # With the OR clause:
        #   - If created_at is STRICTLY less than cursor → always include ✅
        #   - If created_at is EQUAL → use id as tiebreaker ✅
        #     Include only IDs strictly less than cursor_id
        #     (because we sorted by id DESC, smaller IDs come "after" in our list)
        #
        # Visual example (sorted by created_at DESC, id DESC):
        #   Row: created_at=2024-03, id=100   ← page 1
        #   Row: created_at=2024-03, id=80    ← page 1
        #   Row: created_at=2024-03, id=60    ← CURSOR (last item on page 1)
        #   Row: created_at=2024-03, id=40    ← page 2 (same timestamp, smaller id ✅)
        #   Row: created_at=2024-02, id=999   ← page 2 (earlier timestamp ✅)

        params["cursor_created_at"] = cursor_created_at
        params["cursor_id"] = cursor_id

        if category:
            sql = base_select + """
                WHERE category = :category
                  AND (
                    created_at < :cursor_created_at
                    OR (created_at = :cursor_created_at AND id::text < :cursor_id)
                  )
            """ + order_and_limit
            params["category"] = category
        else:
            sql = base_select + """
                WHERE (
                    created_at < :cursor_created_at
                    OR (created_at = :cursor_created_at AND id::text < :cursor_id)
                )
            """ + order_and_limit

    # ── Execute the query ─────────────────────────────────────────────────────
    #
    # text(sql) wraps our raw SQL string for SQLAlchemy
    # db.execute() runs it and returns rows
    # .mappings() makes each row accessible like a dict: row["name"]
    # .all() fetches all results into a Python list
    rows = db.execute(text(sql), params).mappings().all()

    # ── Apply the +1 trick ────────────────────────────────────────────────────
    # We fetched limit+1 rows. If we got more than limit, there's a next page.
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]   # drop the extra item we fetched for the check

    # ── Build the next cursor ─────────────────────────────────────────────────
    # The cursor always points to the LAST item in the current page.
    # The client sends this cursor to get the next page.
    next_cursor: Optional[str] = None
    if has_more and rows:
        last_row = rows[-1]   # last item in current page
        next_cursor = encode_cursor(last_row["created_at"], last_row["id"])

    # ── Convert rows to Pydantic objects ──────────────────────────────────────
    # SQLAlchemy RowMapping objects → ProductOut Pydantic models
    products = [ProductOut.model_validate(dict(row)) for row in rows]

    # ── Return the response ───────────────────────────────────────────────────
    return ProductListResponse(
        data=products,
        pagination=PaginationInfo(
            limit=limit,
            has_more=has_more,
            next_cursor=next_cursor,
        ),
        meta={"category_filter": category},
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTE 2: GET /products/{id}  — get a single product
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/{product_id}",
    response_model=ProductOut,
    summary="Get product by ID",
)
async def get_product(
    product_id: str,        # FastAPI extracts this from the URL path automatically
    db: Session = Depends(get_db),
) -> ProductOut:

    # Query for a single product by primary key
    # db.get() is SQLAlchemy's shortcut for SELECT ... WHERE id = ?
    # Returns None if not found (doesn't crash)
    product = db.get(Product, product_id)

    if product is None:
        # 404 Not Found — standard HTTP code for "resource doesn't exist"
        raise HTTPException(status_code=404, detail="Product not found")

    return ProductOut.model_validate(product)


# ═══════════════════════════════════════════════════════════════════════════════
# CATEGORIES ROUTER — separate prefix, same file for simplicity
# ═══════════════════════════════════════════════════════════════════════════════

# A second router, same file — for /categories endpoints
categories_router = APIRouter(prefix="/categories", tags=["categories"])


@categories_router.get(
    "/",
    response_model=CategoryListResponse,
    summary="List all categories",
    description="Returns all product categories with their product counts.",
)
async def list_categories(db: Session = Depends(get_db)) -> CategoryListResponse:

    # GROUP BY query: count products in each category
    # This is raw SQL because there's no good ORM shortcut for GROUP BY + COUNT
    sql = """
        SELECT category AS name, COUNT(*) AS count
        FROM products
        GROUP BY category
        ORDER BY count DESC, category ASC
    """
    # ORDER BY count DESC: most popular category first
    # category ASC: alphabetical as tiebreaker

    rows = db.execute(text(sql)).mappings().all()

    categories = [CategoryOut(name=row["name"], count=row["count"]) for row in rows]

    return CategoryListResponse(
        data=categories,
        total=len(categories),
    )
