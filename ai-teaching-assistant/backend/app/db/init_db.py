"""
app/db/init_db.py
──────────────────
Standalone script to create all Postgres tables.

Reads POSTGRES_URL from backend/.env and creates all tables defined in
postgres.py using SQLAlchemy's synchronous engine (not async — this only
runs once during initial setup).

Usage:
    cd backend
    python -m app.db.init_db
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from dotenv import load_dotenv
load_dotenv()

from app.db.postgres import init_db

if __name__ == "__main__":
    print("Creating Postgres tables...")
    init_db()
