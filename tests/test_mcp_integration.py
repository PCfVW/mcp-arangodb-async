"""Integration tests for MCP server functionality."""

import pytest
import json
from unittest.mock import Mock, patch, AsyncMock, mock_open
from mcp_arangodb_async.entry import server, _json_content
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY
from mcp_arangodb_async.models import QueryArgs, InsertArgs, BackupArgs
import mcp.types as types


class TestMCPIntegration:
    """Test MCP server integration and tool execution."""

    def setup_method(self):
        """Set up test fixtures."""
        self.mock_db = Mock()
        self.mock_client = Mock()

    def test_json_content_helper(self):
        """Test JSON content conversion helper."""
        data = {"test": "value", "number": 42}
        result = _json_content(data)
        
        assert len(result) == 1
        assert isinstance(result[0], types.TextContent)
        assert result[0].type == "text"
        
        parsed_data = json.loads(result[0].text)
        assert parsed_data == {"test": "value", "number": 42}

    @pytest.mark.asyncio
    async def test_list_tools(self):
        """Test MCP tool listing."""
        tools = await server._handlers["list_tools"]()

        assert len(tools) == len(TOOL_REGISTRY)
        tool_names = [tool.name for tool in tools]

        expected_tools = [
            "arango_query",
            "arango_list_collections",
            "arango_insert",
            "arango_update",
            "arango_remove",
            "arango_create_collection",
            "arango_backup"
        ]

        for expected in expected_tools:
            assert expected in tool_names

    @pytest.mark.asyncio
    async def test_list_tools_full_set(self):
        """Test MCP tool listing with full tool set including new graph management tools."""
        tools = await server._handlers["list_tools"]()

        tool_names = [tool.name for tool in tools]

        # Test that new graph management tools are included
        new_graph_tools = [
            "arango_backup_graph",
            "arango_restore_graph",
            "arango_backup_named_graphs",
            "arango_validate_graph_integrity",
            "arango_graph_statistics"
        ]

        for tool in new_graph_tools:
            assert tool in tool_names, f"New graph tool {tool} not found in tool list"

        # Verify we have significantly more tools now
        assert len(tools) == len(TOOL_REGISTRY)

    @pytest.mark.asyncio
    async def test_call_tool_validation_error(self):
        """Test tool call with validation error."""
        # Mock server context
        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}
            
            # Call with invalid arguments (missing required query)
            result = await server._handlers["call_tool"]("arango_query", {})
            
            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert "error" in response_data
            assert response_data["error"] == "ValidationError"

    @pytest.mark.asyncio
    async def test_call_tool_database_unavailable(self):
        """Test tool call when database is unavailable."""
        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": None, "client": None}

            # Mock get_client_and_db to raise an exception so lazy connection fails
            with patch('mcp_arangodb_async.entry.get_client_and_db') as mock_get_db:
                mock_get_db.side_effect = Exception("Connection failed")

                result = await server._handlers["call_tool"]("arango_query", {"query": "RETURN 1"})

                assert len(result) == 1
                response_data = json.loads(result[0].text)
                assert response_data["error"] == "Database unavailable"

    @pytest.mark.asyncio
    async def test_call_tool_query_success(self):
        """Test successful query tool call."""
        # Setup mock database to return iterable cursor
        mock_cursor = [{"result": "success"}]
        self.mock_db.aql.execute.return_value = mock_cursor

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            result = await server._handlers["call_tool"]("arango_query", {
                "query": "RETURN 1",
                "bind_vars": {"test": "value"}
            })

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert response_data == [{"result": "success"}]

            # Verify database was called with correct query
            self.mock_db.aql.execute.assert_called_once_with(
                "RETURN 1",
                bind_vars={"test": "value"}
            )

    @pytest.mark.asyncio
    async def test_call_tool_list_collections_success(self):
        """Test successful list collections tool call."""
        # Setup mock database to return iterable collections
        mock_collections = [
            {"name": "users", "isSystem": False},
            {"name": "products", "isSystem": False},
            {"name": "_system", "isSystem": True}  # Should be filtered out
        ]
        self.mock_db.collections.return_value = mock_collections

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            result = await server._handlers["call_tool"]("arango_list_collections", {})

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert response_data == ["users", "products"]

    @pytest.mark.asyncio
    async def test_call_tool_insert_success(self):
        """Test successful insert tool call."""
        # Setup mock collection to return insert result
        mock_collection = Mock()
        mock_collection.insert.return_value = {"_id": "users/123", "_key": "123", "_rev": "_abc"}
        self.mock_db.collection.return_value = mock_collection

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            result = await server._handlers["call_tool"]("arango_insert", {
                "collection": "users",
                "document": {"name": "John", "age": 30}
            })

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert response_data["_id"] == "users/123"

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self):
        """Test call to unknown tool."""
        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}
            
            result = await server._handlers["call_tool"]("unknown_tool", {})
            
            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert "Unknown tool" in response_data["error"]

    @pytest.mark.asyncio
    async def test_call_tool_handler_exception(self):
        """Test tool call when handler raises exception."""
        # Setup mock database to raise exception when executing query
        self.mock_db.aql.execute.side_effect = Exception("Handler error")

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            result = await server._handlers["call_tool"]("arango_query", {"query": "RETURN 1"})

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            # handle_errors is applied to every registered tool: structured
            # error with exception type, no bare {error, tool} fallback.
            # Additive: code/severity/code_chain are added, error/type unchanged.
            assert {k: response_data[k] for k in ("error", "type")} == {
                "error": "Operation failed: Handler error",
                "type": "Exception",
            }
            assert response_data["code"] == "internal.unexpected"

    @pytest.mark.asyncio
    async def test_call_tool_backup_graph_success(self):
        """Test successful backup graph tool call."""
        # Setup mock database with proper graph structure
        mock_graph = Mock()
        # Note: python-arango returns snake_case keys, not camelCase
        mock_graph.properties.return_value = {
            "name": "test_graph",
            "edge_definitions": [
                {"edge_collection": "edges", "from_vertex_collections": ["vertices"], "to_vertex_collections": ["vertices"]}
            ],
            "orphan_collections": []
        }
        self.mock_db.has_graph.return_value = True
        self.mock_db.graph.return_value = mock_graph

        # Mock collections for backup
        mock_edge_collection = Mock()
        mock_edge_collection.all.return_value = [{"_id": "edges/1", "_from": "vertices/1", "_to": "vertices/2"}]
        mock_vertex_collection = Mock()
        mock_vertex_collection.all.return_value = [{"_id": "vertices/1", "name": "vertex1"}]

        self.mock_db.has_collection.return_value = True
        self.mock_db.collection.side_effect = lambda name: mock_edge_collection if name == "edges" else mock_vertex_collection

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            with patch('builtins.open', mock_open()) as mock_file:
                result = await server._handlers["call_tool"](
                    "arango_backup_graph",
                    {"graph_name": "test_graph", "output_dir": "/tmp/backup"}
                )

                assert len(result) == 1
                response_data = json.loads(result[0].text)
                assert response_data["graph_name"] == "test_graph"
                assert response_data["total_documents"] > 0

    @pytest.mark.asyncio
    async def test_call_tool_backup_graph_validation_error(self):
        """Test backup graph tool call with validation error."""
        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            # Missing required graph_name field
            result = await server._handlers["call_tool"]("arango_backup_graph", {})

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert "error" in response_data
            assert response_data["error"] == "ValidationError"
            assert "details" in response_data

    @pytest.mark.asyncio
    async def test_call_tool_graph_statistics_with_aliases(self):
        """Test graph statistics tool call with field aliases."""
        # Setup mock database with proper graph structure
        mock_graph = Mock()
        # Note: python-arango returns snake_case keys, not camelCase
        mock_graph.properties.return_value = {
            "name": "test_graph",
            "edge_definitions": [
                {"edge_collection": "edges", "from_vertex_collections": ["vertices"], "to_vertex_collections": ["vertices"]}
            ],
            "orphan_collections": []
        }
        self.mock_db.has_graph.return_value = True
        self.mock_db.graph.return_value = mock_graph

        # Mock collections with proper count methods
        mock_vertex_collection = Mock()
        mock_vertex_collection.count.return_value = 10
        mock_edge_collection = Mock()
        mock_edge_collection.count.return_value = 5

        self.mock_db.has_collection.return_value = True
        self.mock_db.collection.side_effect = lambda name: mock_edge_collection if name == "edges" else mock_vertex_collection

        # Mock AQL query execution for statistics
        self.mock_db.aql.execute.return_value = []

        with patch.object(server, 'request_context') as mock_ctx:
            mock_ctx.lifespan_context = {"db": self.mock_db, "client": self.mock_client}

            # Use aliases (camelCase)
            result = await server._handlers["call_tool"](
                "arango_graph_statistics",
                {
                    "graphName": "test_graph",  # alias for graph_name
                    "includeDegreeDistribution": False,  # alias for include_degree_distribution
                    "sampleSize": 200  # alias for sample_size
                }
            )

            assert len(result) == 1
            response_data = json.loads(result[0].text)
            assert response_data["graphs_analyzed"] == 1


class TestServerLifespan:
    """Test server lifespan management."""

    @pytest.mark.asyncio
    @patch('mcp_arangodb_async.entry.ConfigFileLoader')
    @patch('mcp_arangodb_async.entry.MultiDatabaseConnectionManager')
    @patch('mcp_arangodb_async.entry.resolve_database')
    async def test_server_lifespan_success(self, mock_resolve_database, mock_db_manager_class, mock_config_loader_class):
        """Test successful server lifespan initialization."""
        from mcp_arangodb_async.entry import server_lifespan
        
        # Setup ConfigFileLoader mock
        mock_config_loader = Mock()
        mock_config_loader.get_configured_databases.return_value = {"default": Mock()}
        mock_config_loader.config_path = "config/databases.yaml"
        mock_config_loader_class.return_value = mock_config_loader
        
        # Setup MultiDatabaseConnectionManager mock
        mock_db_manager = Mock()
        mock_client = Mock()
        mock_db = Mock()
        # Make all async methods awaitable
        mock_db_manager.get_connection = AsyncMock(return_value=(mock_client, mock_db))
        mock_db_manager.initialize = AsyncMock()
        mock_db_manager.close_all = AsyncMock()
        mock_db_manager_class.return_value = mock_db_manager
        
        # Setup resolve_database mock
        mock_resolve_database.return_value = "default"
        
        # Test lifespan context manager
        async with server_lifespan(server) as context:
            assert context["db"] == mock_db
            assert context["client"] == mock_client
            assert context["config_loader"] == mock_config_loader
        
        # Verify cleanup
        mock_client.close.assert_called_once()

    @pytest.mark.asyncio
    @patch('mcp_arangodb_async.entry.load_config')
    @patch('mcp_arangodb_async.entry.get_client_and_db')
    @patch('mcp_arangodb_async.entry.ConfigFileLoader')
    async def test_server_lifespan_connection_failure(self, mock_config_loader_class, mock_get_client, mock_load_config):
        """Test server lifespan with connection failure."""
        from mcp_arangodb_async.entry import server_lifespan
        
        # Setup ConfigFileLoader mock
        mock_config_loader = Mock()
        mock_config_loader.get_configured_databases.return_value = {"default": Mock()}
        mock_config_loader.config_path = "config/databases.yaml"
        mock_config_loader_class.return_value = mock_config_loader
        
        # Setup mocks
        mock_config = Mock()
        mock_load_config.return_value = mock_config
        mock_get_client.side_effect = Exception("Connection failed")
        
        # Test lifespan context manager with connection failure
        async with server_lifespan(server) as context:
            assert context["db"] is None
            assert context["client"] is None

    @pytest.mark.asyncio
    @patch('mcp_arangodb_async.entry.ConfigFileLoader')
    @patch('mcp_arangodb_async.entry.MultiDatabaseConnectionManager')
    @patch('mcp_arangodb_async.entry.resolve_database')
    async def test_server_lifespan_retry_logic(self, mock_resolve_database, mock_db_manager_class, mock_config_loader_class):
        """Test server lifespan retry logic."""
        from mcp_arangodb_async.entry import server_lifespan
        
        # Setup ConfigFileLoader mock
        mock_config_loader = Mock()
        mock_config_loader.get_configured_databases.return_value = {"default": Mock()}
        mock_config_loader.config_path = "config/databases.yaml"
        mock_config_loader_class.return_value = mock_config_loader
        
        # Setup MultiDatabaseConnectionManager mock
        mock_db_manager = Mock()
        mock_client = Mock()
        mock_db = Mock()
        
        # First call fails, second succeeds
        mock_db_manager.get_connection = AsyncMock(side_effect=[
            Exception("First attempt failed"),
            (mock_client, mock_db)
        ])
        # Make other async methods awaitable
        mock_db_manager.initialize = AsyncMock()
        mock_db_manager.close_all = AsyncMock()
        mock_db_manager_class.return_value = mock_db_manager
        
        # Setup resolve_database mock
        mock_resolve_database.return_value = "default"
        
        with patch.dict('os.environ', {'ARANGO_CONNECT_RETRIES': '2', 'ARANGO_CONNECT_DELAY_SEC': '0.01'}):
            async with server_lifespan(server) as context:
                assert context["db"] == mock_db
                assert context["client"] == mock_client

        # Verify retry happened
        assert mock_db_manager.get_connection.call_count == 2

class TestRemovedWorkflowToolsAbsent:
    """Regression guard: the workflow and runtime-discovery tools stay removed.

    Cycle-002 removed the workflow, category and usage-stats tools. Cycle-003
    restored per-session tool search/load/unload; cycle-005 removed them again
    (PI decision 2026-11-02) because a tools/list that varies per connection
    breaks the 2026-07-28 MCP spec revision. The tool list is static: every
    tool is advertised upfront and the client decides what to do with it.
    """

    REMOVED_TOOL_NAMES = [
        "arango_list_tools_by_category",
        "arango_switch_workflow",
        "arango_get_active_workflow",
        "arango_list_workflows",
        "arango_advance_workflow_stage",
        "arango_get_tool_usage_stats",
        "arango_search_tools",
        "arango_load_tools",
        "arango_unload_tools",
    ]

    def test_removed_tools_not_in_registry(self):
        """Removed tools must not be present in TOOL_REGISTRY."""
        from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

        for name in self.REMOVED_TOOL_NAMES:
            assert name not in TOOL_REGISTRY, f"Removed tool {name} is still registered"

    @pytest.mark.asyncio
    async def test_removed_tools_not_advertised(self):
        """Removed tools must not appear in the advertised full tool list."""
        tools = await server._handlers["list_tools"]()
        tool_names = [tool.name for tool in tools]

        for name in self.REMOVED_TOOL_NAMES:
            assert name not in tool_names, f"Removed tool {name} is still advertised"

    @pytest.mark.asyncio
    async def test_advertised_list_equals_registry(self):
        """The full tool list is exactly the registry: static, no filtering."""
        from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

        tools = await server._handlers["list_tools"]()

        assert [t.name for t in tools] == list(TOOL_REGISTRY)

    @pytest.mark.asyncio
    async def test_server_does_not_advertise_tools_list_changed(self):
        """run_stdio must not advertise tools.listChanged.

        The tool list is static, so the server must not claim it can change.
        Asserted against what run_stdio actually passes to the SDK rather
        than a NotificationOptions the test builds itself.
        """
        from contextlib import asynccontextmanager
        from mcp_arangodb_async import entry

        captured = {}

        @asynccontextmanager
        async def fake_stdio_server():
            yield (Mock(), Mock())

        async def fake_run(read_stream, write_stream, init_options):
            captured["init_options"] = init_options

        with patch.object(
            entry.mcp.server.stdio, "stdio_server", fake_stdio_server
        ), patch.object(entry.server, "run", fake_run):
            await entry.run_stdio()

        caps = captured["init_options"].capabilities
        assert caps.tools is not None, "tools capability not advertised at all"
        assert not caps.tools.listChanged
