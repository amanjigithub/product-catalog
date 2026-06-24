# app/database.py
# ─────────────────────────────────────────────────────────────────────────────
# This file does ONE job: set up the connection between Python and PostgreSQL.
#
# Every other file in the app will import from here.
# Think of this as "the plumbing" — you set it up once and forget it.
# ─────────────────────────────────────────────────────────────────────────────

import os                          # built-in Python module to read env variables
from dotenv import load_dotenv     # reads the .env file into os.environ
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

# ── Step 1: Load environment variables ───────────────────────────────────────
#
# dotenv reads your .env file line by line and loads each KEY=VALUE pair
# into os.environ (Python's dictionary of environment variables).
#
# After this line:
#   os.getenv("DATABASE_URL") returns your actual connection string
#
# Without this line, os.getenv("DATABASE_URL") returns None on local dev
# (On Render/production, environment variables are set in the dashboard
# so dotenv does nothing there — that's fine)
load_dotenv()

# ── Step 2: Read the DATABASE_URL ────────────────────────────────────────────
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    # Fail loudly if misconfigured — a clear error beats a confusing crash later
    raise ValueError(
        "DATABASE_URL environment variable is not set!\n"
        "Did you create a .env file? See .env.example for the format."
    )

# ── Step 3: Create the Engine ────────────────────────────────────────────────
#
# The "engine" is SQLAlchemy's core object. It represents a connection pool
# to your database.
#
# What is a connection pool?
#   Opening a new database connection is slow (~20-100ms).
#   A pool keeps several connections OPEN and ready, so each request
#   can borrow one instantly instead of opening a new one each time.
#
# pool_pre_ping=True:
#   Neon (serverless) auto-suspends after inactivity.
#   When it wakes up, existing connections are dead.
#   pool_pre_ping sends a "SELECT 1" before each use to test if the
#   connection is alive. If dead, it gets a fresh one automatically.
#   Without this, you'd get "connection closed" errors after idle periods.
#
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,   # handles Neon's auto-suspend gracefully
    pool_size=5,          # keep 5 connections open at all times
    max_overflow=10,      # allow up to 10 extra when pool is full
    echo=False,           # set True during dev to print every SQL query
)

# ── Step 4: Create the SessionLocal factory ──────────────────────────────────
#
# A "session" represents ONE unit of work with the database.
# Think of it like a shopping cart: you add queries to it, then
# either "commit" (checkout/save) or "rollback" (cancel).
#
# SessionLocal is a FACTORY — calling it creates a new session object.
# We create one session per API request, then close it when the request ends.
#
# autocommit=False: We manually control when to commit (safer)
# autoflush=False:  Don't auto-send queries to DB mid-session (we control this)
# bind=engine:      Which database to connect to
#
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

# ── Step 5: Create the Base class ────────────────────────────────────────────
#
# All our SQLAlchemy models (table definitions) will inherit from Base.
# This is how SQLAlchemy knows "these Python classes represent database tables".
#
# We use the modern SQLAlchemy 2.0 style (DeclarativeBase)
class Base(DeclarativeBase):
    pass

# ── Step 6: Dependency function for FastAPI ──────────────────────────────────
#
# FastAPI uses "dependency injection" — when a route function needs the DB,
# it declares a parameter like:  db: Session = Depends(get_db)
# FastAPI sees "Depends(get_db)" and calls get_db() automatically.
#
# This is a GENERATOR function (uses yield instead of return).
# How it works:
#   1. Code before yield runs FIRST → creates a new session
#   2. The session is passed to the route function
#   3. The route function runs and does its DB work
#   4. Code after yield runs AFTER → always closes the session
#
# The "finally" block ensures the session is ALWAYS closed,
# even if an exception/error occurs inside the route. This prevents
# connection leaks (sessions left open forever = pool exhaustion).
#
def get_db():
    db = SessionLocal()   # create a new session
    try:
        yield db          # hand it to the route function
    finally:
        db.close()        # always close it when done
