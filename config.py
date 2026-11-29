import os

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/cbse_analyser"
)

# For SQLite fallback during development
SQLITE_URL = "sqlite:///./cbse_analyser.db"

# Use PostgreSQL if available, else SQLite
def get_database_url():
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        # Render uses postgres:// but SQLAlchemy needs postgresql://
        if db_url.startswith("postgres://"):
            db_url = db_url.replace("postgres://", "postgresql://", 1)
        # Ensure sslmode=require for NeonDB and Supabase connections
        if "sslmode" not in db_url and ("neon" in db_url or "supabase" in db_url or "pooler" in db_url):
            separator = "&" if "?" in db_url else "?"
            db_url += f"{separator}sslmode=require"
        return db_url
    return SQLITE_URL
