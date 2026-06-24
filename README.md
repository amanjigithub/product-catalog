# Product Catalog API

A backend API for browsing 200,000 products with **cursor-based pagination** — fast, and consistent even while data is being added or updated.

Built with **Python + FastAPI + PostgreSQL (Neon)**, deployed on **Render**.

---

## Live Demo

- **API:** `https://your-app.onrender.com`
- **Swagger UI (interactive docs):** `https://your-app.onrender.com/docs`

---

## Key Feature: Stable Pagination

Traditional `OFFSET` pagination breaks when rows are inserted mid-browse — users see duplicate or missing products. This API uses **cursor-based pagination**: each page is anchored to a `(created_at, id)` position. New products can be added without affecting in-progress browsing sessions.

See `documents/03-pagination-deep-dive.md` for the full explanation.

---

## Endpoints

| Method | URL | Description |
|---|---|---|
| `GET` | `/products` | List products (newest first), paginated |
| `GET` | `/products?category=Electronics` | Filter by category |
| `GET` | `/products?cursor=<token>` | Next page |
| `GET` | `/products/{id}` | Get single product |
| `GET` | `/categories` | All categories with counts |
| `GET` | `/health` | Health check |
| `GET` | `/docs` | Interactive Swagger UI |

---

## Local Setup

```bash
# 1. Clone the repo
git clone https://github.com/yourusername/product-catalog
cd product-catalog

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate      # Mac/Linux
# .\venv\Scripts\activate     # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create .env from template
cp .env.example .env
# Edit .env and fill in your Neon DATABASE_URL

# 5. Seed the database (generates 200,000 products in ~30 seconds)
python scripts/seed.py

# 6. Run the API
uvicorn app.main:app --reload

# Now open: http://localhost:8000/docs
```

---

## Project Structure

```
product-catalog/
├── app/
│   ├── main.py          # FastAPI app, middleware, router registration
│   ├── database.py      # PostgreSQL connection, session factory
│   ├── models.py        # SQLAlchemy Product model + indexes
│   ├── schemas.py       # Pydantic response shapes
│   └── routers/
│       └── products.py  # /products and /categories endpoints + cursor logic
├── scripts/
│   └── seed.py          # Generates 200,000 products via PostgreSQL COPY
├── documents/           # Architecture & design docs
├── requirements.txt
├── Procfile             # Render deployment command
└── .env.example         # Environment variable template
```

---

## Design Decisions

- **Cursor pagination over OFFSET** — O(log n) at any page depth, stable during writes
- **Sort by `created_at DESC, id DESC`** — `created_at` is immutable (stable sort), `id` breaks ties
- **PostgreSQL COPY for seeding** — loads 200k rows in ~30s vs. 15+ mins with a loop
- **Composite index `(category, created_at, id)`** — covers both filtered and unfiltered queries
- **`pool_pre_ping=True`** — handles Neon's serverless auto-suspend gracefully
