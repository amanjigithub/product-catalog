# app/main.py
# ─────────────────────────────────────────────────────────────────────────────
# This is the ENTRY POINT of the entire application.
# When you run: uvicorn app.main:app
#   - Python imports this file (app/main.py)
#   - Finds the variable named "app"
#   - Uvicorn starts an HTTP server around it
#
# This file ties everything together:
#   database.py → models.py → routers/products.py → main.py
# ─────────────────────────────────────────────────────────────────────────────

from contextlib import asynccontextmanager   # for startup/shutdown lifecycle

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles  # serves HTML/CSS/JS files
from sqlalchemy import text

from app.database import Base, engine, get_db
from app.models import Product                        # importing triggers model registration
from app.routers.products import router as products_router
from app.routers.products import categories_router
from app.schemas import HealthResponse


# ── Lifespan: startup & shutdown logic ───────────────────────────────────────
#
# FastAPI lets you run code when the app STARTS UP and when it SHUTS DOWN.
# We use this to auto-create the database table if it doesn't exist yet.
#
# @asynccontextmanager turns a generator function into a context manager.
# Code BEFORE yield = startup.  Code AFTER yield = shutdown.
#
# Why create tables on startup?
#   On Render, you can't run one-off commands easily on the free tier.
#   Auto-creating tables means the app just works after first deploy —
#   no separate "run migrations" step needed for this simple project.
#
@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── STARTUP ──────────────────────────────────────────────────────────────
    print("🚀 Starting up Product Catalog API...")

    # create_all() checks if each table exists; only creates it if missing.
    # It reads all classes that inherit from Base (our Product model).
    # Safe to call every time — it's idempotent (running it twice does nothing).
    Base.metadata.create_all(bind=engine)
    print("✅ Database tables ready.")

    yield   # ← app runs here, handling requests

    # ── SHUTDOWN ─────────────────────────────────────────────────────────────
    # Nothing special to clean up — SQLAlchemy's connection pool closes itself.
    print("👋 Shutting down.")


# ── Create the FastAPI application ────────────────────────────────────────────
#
# FastAPI() creates the application object. Everything hangs off this.
#
# title, description, version: shown in the auto-generated Swagger UI at /docs
# lifespan: the startup/shutdown function we defined above
#
app = FastAPI(
    title="Product Catalog API",
    description=(
        "Browse 200,000 products with fast cursor-based pagination.\n\n"
        "**Key feature:** Adding/updating products while browsing never causes "
        "duplicate or missing items."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ── CORS Middleware ───────────────────────────────────────────────────────────
#
# CORS = Cross-Origin Resource Sharing.
# Browsers BLOCK JavaScript on one domain from calling APIs on another domain
# UNLESS the API explicitly says "it's okay".
#
# Example: Your UI is at https://my-app.netlify.app
#          Your API is at https://my-api.onrender.com
# Browser says: "Different domains! I'll block this unless the API allows it."
#
# CORSMiddleware tells the browser: "all origins are allowed" (allow_origins=["*"])
# This is fine for a public API. For a private API, list specific allowed origins.
#
# allow_credentials=True:  allow cookies/auth headers
# allow_methods=["*"]:     allow GET, POST, PUT, DELETE, etc.
# allow_headers=["*"]:     allow any HTTP headers
#
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # ← in production, restrict to your UI's domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Register Routers ──────────────────────────────────────────────────────────
#
# include_router() plugs a router into the main app.
# The router's prefix was already set in products.py (/products, /categories).
# All routes from those files become part of this app.
#
app.include_router(products_router)     # → /products, /products/{id}
app.include_router(categories_router)   # → /categories

# ── Serve the UI ──────────────────────────────────────────────────────────────
#
# StaticFiles serves everything inside the ui/ folder at the /ui URL prefix.
#
# html=True means: when someone visits just /ui (not /ui/index.html),
# FastAPI automatically serves ui/index.html — works like a web server.
#
# IMPORTANT: mount AFTER registering API routes.
# If you mount "/" first, StaticFiles catches all requests before FastAPI
# can route them to the API endpoints.
#
import os
if os.path.exists("ui"):
    app.mount("/ui", StaticFiles(directory="ui", html=True), name="ui")


# ── Root endpoint ─────────────────────────────────────────────────────────────
@app.get("/", tags=["root"], include_in_schema=False)
async def root():
    return {
        "message": "Product Catalog API is running!",
        "ui":      "/ui",        # ← the product browser UI
        "docs":    "/docs",      # Swagger UI — interactive API explorer
        "health":  "/health",
    }


# ── Health check endpoint ─────────────────────────────────────────────────────
#
# /health is a standard pattern for production services.
# Render (and other platforms) can ping this to verify the app is alive.
# Monitoring tools also use it.
#
# We check the DB connection too — an app that can't reach its DB is "unhealthy"
# even if the HTTP server is running.
#
@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health_check():
    db_status = "disconnected"

    try:
        # get_db() is a generator, so we call next() to get the session
        db = next(get_db())

        # SELECT 1 is the simplest possible query — just checks if DB responds
        db.execute(text("SELECT 1"))
        db_status = "connected"
        db.close()
    except Exception as e:
        print(f"Database health check failed: {e}")

    return HealthResponse(
        status="ok" if db_status == "connected" else "degraded",
        database=db_status,
    )