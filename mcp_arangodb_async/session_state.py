"""Session state management for multi-tenancy.

This module provides per-session state isolation for the focused database
context used by the multi-tenancy tools and by database resolution.
"""

import asyncio
from typing import Dict, Optional


class SessionState:
    """Manages per-session state for multi-database access.
    
    Provides isolation boundary for different agents (sessions) to work with
    different databases without interference.
    
    Thread-safe using asyncio.Lock for state mutations.
    """

    def __init__(self):
        """Initialize SessionState with empty state dictionaries."""
        self._focused_database: Dict[str, Optional[str]] = {}
        self._lock = asyncio.Lock()

    def initialize_session(self, session_id: str) -> None:
        """Initialize new session with default values.
        
        Args:
            session_id: Unique session identifier
        """
        self._focused_database[session_id] = None

    def has_session(self, session_id: str) -> bool:
        """Check if session exists.
        
        Args:
            session_id: Unique session identifier
            
        Returns:
            True if session exists, False otherwise
        """
        return session_id in self._focused_database

    async def set_focused_database(self, session_id: str, database_key: Optional[str]) -> None:
        """Set focused database for session (async-safe).

        Args:
            session_id: Unique session identifier
            database_key: Database key to focus on, or None to unset the focused database
        """
        async with self._lock:
            self._focused_database[session_id] = database_key

    def get_focused_database(self, session_id: str) -> Optional[str]:
        """Get focused database for session.
        
        Args:
            session_id: Unique session identifier
            
        Returns:
            Database key or None if not set
        """
        return self._focused_database.get(session_id)

    def cleanup_session(self, session_id: str) -> None:
        """Clean up session state on client disconnect.

        Args:
            session_id: Unique session identifier
        """
        self._focused_database.pop(session_id, None)

    def cleanup_all(self) -> None:
        """Clean up all session state."""
        self._focused_database.clear()

