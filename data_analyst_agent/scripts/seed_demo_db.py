"""CLI helper to populate or reset the demo SQLite database."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.connectors.demo_data import ensure_demo_database
from app.utils.config import get_settings


def main() -> None:
    """Rebuild the deterministic demo_ecommerce.db SQLite database on demand."""
    settings = get_settings()
    db_path = settings.resolve_path(settings.storage.demo_db_path)
    ensure_demo_database(db_path, force_rebuild=True)
    print(f"Demo SQLite database created at: {db_path}")


if __name__ == "__main__":
    main()
