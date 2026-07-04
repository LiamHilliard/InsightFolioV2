"""
Bridge from the Flask app to the standalone ingestion pipeline
(backend/data_pipeline). The pipeline is a sibling package of flask_app, so
it isn't importable from the app's cwd without putting backend/ on sys.path.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_pipeline.pipeline import run_ingestion, run_update  # noqa: E402
from data_pipeline.providers.base import AssetClass  # noqa: E402

__all__ = ["run_ingestion", "run_update", "AssetClass", "app_db_path"]


def app_db_path(sqlalchemy_uri: str) -> str | None:
    """Extract the SQLite file path from the app's configured URI."""
    prefix = "sqlite:///"
    if sqlalchemy_uri.startswith(prefix):
        return sqlalchemy_uri[len(prefix):]
    return None
