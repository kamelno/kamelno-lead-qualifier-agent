"""
Shared FastAPI dependencies.
Imported by route handlers — keeps routes clean.
"""

from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_api_key
from app.db.session import get_db

# Re-export for convenient import in routes
__all__ = ["get_db", "require_api_key", "AsyncSession", "Depends", "AsyncGenerator"]
