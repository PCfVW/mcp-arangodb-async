"""Unit tests for SessionState component."""

import pytest
import asyncio
from mcp_arangodb_async.session_state import SessionState


class TestSessionState:
    """Test SessionState component for per-session state management."""

    def setup_method(self):
        """Set up test fixtures."""
        self.session_state = SessionState()

    def test_initialize_session(self):
        """Test session initialization with default values."""
        session_id = "test_session_1"

        self.session_state.initialize_session(session_id)

        assert self.session_state.get_focused_database(session_id) is None

    def test_has_session(self):
        """Test session existence check."""
        session_id = "test_session_1"

        assert not self.session_state.has_session(session_id)

        self.session_state.initialize_session(session_id)

        assert self.session_state.has_session(session_id)

    @pytest.mark.asyncio
    async def test_set_and_get_focused_database(self):
        """Test setting and getting focused database."""
        session_id = "test_session_1"
        self.session_state.initialize_session(session_id)

        await self.session_state.set_focused_database(session_id, "production")

        assert self.session_state.get_focused_database(session_id) == "production"

    @pytest.mark.asyncio
    async def test_unset_focused_database(self):
        """Test unsetting the focused database with None."""
        session_id = "test_session_1"
        self.session_state.initialize_session(session_id)

        await self.session_state.set_focused_database(session_id, "production")
        await self.session_state.set_focused_database(session_id, None)

        assert self.session_state.get_focused_database(session_id) is None
        # Unsetting must not destroy the session itself
        assert self.session_state.has_session(session_id)

    def test_cleanup_session(self):
        """Test session cleanup."""
        session_id = "test_session_1"
        self.session_state.initialize_session(session_id)

        self.session_state.cleanup_session(session_id)

        assert not self.session_state.has_session(session_id)
        assert self.session_state.get_focused_database(session_id) is None

    def test_cleanup_all(self):
        """Test cleanup of all sessions."""
        self.session_state.initialize_session("session_1")
        self.session_state.initialize_session("session_2")
        self.session_state.initialize_session("session_3")

        self.session_state.cleanup_all()

        assert not self.session_state.has_session("session_1")
        assert not self.session_state.has_session("session_2")
        assert not self.session_state.has_session("session_3")

    def test_session_isolation(self):
        """Test that sessions are isolated from each other."""
        session_1 = "session_1"
        session_2 = "session_2"

        self.session_state.initialize_session(session_1)
        self.session_state.initialize_session(session_2)

        # Set different values for each session
        asyncio.run(self.session_state.set_focused_database(session_1, "production"))
        asyncio.run(self.session_state.set_focused_database(session_2, "staging"))

        # Verify isolation
        assert self.session_state.get_focused_database(session_1) == "production"
        assert self.session_state.get_focused_database(session_2) == "staging"

    @pytest.mark.asyncio
    async def test_concurrent_access_safety(self):
        """Test async lock safety with concurrent access."""
        session_id = "test_session_1"
        self.session_state.initialize_session(session_id)

        # Simulate concurrent writes
        async def set_database(db_name: str):
            await self.session_state.set_focused_database(session_id, db_name)
            await asyncio.sleep(0.01)  # Simulate some work

        # Run concurrent operations
        await asyncio.gather(
            set_database("db1"),
            set_database("db2"),
            set_database("db3")
        )

        # Should have one of the values (last write wins)
        result = self.session_state.get_focused_database(session_id)
        assert result in ["db1", "db2", "db3"]

    @pytest.mark.asyncio
    async def test_concurrent_sessions_independent_state(self):
        """Test that concurrent sessions have completely independent state.

        Ensures focused-database isolation under simulated concurrent access
        by two agents, and that cleanup of one session leaves the other intact.
        """
        session_1 = "agent_1_session"
        session_2 = "agent_2_session"

        # Initialize both sessions
        self.session_state.initialize_session(session_1)
        self.session_state.initialize_session(session_2)

        # Simulate concurrent operations from two agents
        async def agent_1_activity():
            """Agent 1: Production database."""
            await self.session_state.set_focused_database(session_1, "production")
            await asyncio.sleep(0.01)  # Simulate work

        async def agent_2_activity():
            """Agent 2: Staging database."""
            await self.session_state.set_focused_database(session_2, "staging")
            await asyncio.sleep(0.01)  # Simulate work

        # Run both agents concurrently
        await asyncio.gather(agent_1_activity(), agent_2_activity())

        # Verify complete isolation - focused database
        assert self.session_state.get_focused_database(session_1) == "production"
        assert self.session_state.get_focused_database(session_2) == "staging"

        # Verify cleanup is isolated
        self.session_state.cleanup_session(session_1)

        # Session 1 should be cleaned up
        assert not self.session_state.has_session(session_1)

        # Session 2 should still be intact
        assert self.session_state.has_session(session_2)
        assert self.session_state.get_focused_database(session_2) == "staging"
