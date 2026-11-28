"""Execution adapters for the platform engine.

Adapters are instantiated per job with an explicit system and environment context.
"""
from core.platform.adapters.api import RestAPIAdapter
from core.platform.adapters.database import ReadOnlyDatabaseAdapter
from core.platform.adapters.ui import AsyncPlaywrightSessions, PlaywrightUIAdapter
from core.platform.adapters.reconciliation import ReconciliationAdapter
from core.platform.adapters.message import MessageEventAdapter
from core.platform.adapters.basic import AssertionAdapter, WaitAdapter

__all__ = ["RestAPIAdapter", "ReadOnlyDatabaseAdapter", "PlaywrightUIAdapter", "AsyncPlaywrightSessions", "ReconciliationAdapter", "MessageEventAdapter", "AssertionAdapter", "WaitAdapter"]
