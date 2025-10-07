# config.py
import os
from pathlib import Path

class Config:
    BASE_DIR = Path(__file__).parent.resolve()
    UPLOAD_FOLDER = BASE_DIR / "uploads"

    # pulled from .env
    DB_USERNAME = os.getenv("DB_USERNAME", "postgres")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "5432")
    DB_NAME = os.getenv("DB_NAME", "optimization_new")

    SQLALCHEMY_DATABASE_URI = (
        f"postgresql+psycopg://{DB_USERNAME}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    TIMEZONE = os.getenv("TZ", "Africa/Johannesburg")
