"""Application configuration loaded from environment variables."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

# Load variables from .env when running locally (no-op if file does not exist).
load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Centralized settings used across the application."""

    app_name: str = os.getenv("APP_NAME", "Data Redundancy Removal System")
    app_env: str = os.getenv("APP_ENV", "development")
    similarity_threshold: float = float(os.getenv("SIMILARITY_THRESHOLD", "0.72"))
    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@localhost:5432/redundancy_db",
    )


settings = Settings()
