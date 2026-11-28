"""Execution adapters for the platform engine.

Adapters are instantiated per job with an explicit system and environment context.
"""
from core.platform.adapters.api import RestAPIAdapter
from core.platform.adapters.database import ReadOnlyDatabaseAdapter
from core.platform.adapters.ui import AsyncPlaywrightSessions, PlaywrightUIAdapter

__all__ = ["RestAPIAdapter", "ReadOnlyDatabaseAdapter", "PlaywrightUIAdapter", "AsyncPlaywrightSessions"]
