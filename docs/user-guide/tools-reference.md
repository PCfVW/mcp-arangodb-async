# Tools Reference

Complete documentation for all 38 MCP tools provided by the mcp-arangodb-async server.

**Audience:** End Users and Developers
**Prerequisites:** Server installed and configured
**Estimated Time:** Reference document (browse as needed)

---

## Table of Contents

1. [Overview](#overview)
2. [Multi-Tenancy Tools (4)](#multi-tenancy-tools-4)
3. [Core Data Operations (7)](#core-data-operations-7)
4. [Indexing & Query Analysis (4)](#indexing--query-analysis-4)
5. [Validation & Bulk Operations (4)](#validation--bulk-operations-4)
6. [Schema Management (2)](#schema-management-2)
7. [Enhanced Query Tools (2)](#enhanced-query-tools-2)
8. [Basic Graph Operations (7)](#basic-graph-operations-7)
9. [Advanced Graph Management (5)](#advanced-graph-management-5)
10. [Tool Aliases (2)](#tool-aliases-2)
11. [Health & Status (1)](#health--status-1)
12. [Toolset](#toolset)
13. [Error Responses](#error-responses)

---

## Overview

The mcp-arangodb-async server provides **38 comprehensive tools** organized into logical categories. Each tool:
- Uses **strict Pydantic validation** for arguments
- Provides **consistent error handling** with detailed messages
- Returns **JSON-serializable results** for easy integration
- Follows **standard handler signature**: `(db: StandardDatabase, args: Dict[str, Any]) -> Dict[str, Any]`

### Multi-Tenancy Support

**32 data operation tools** support an optional `database` parameter for per-tool database override. This enables:
- Working with multiple databases in a single session
- Cross-database comparisons and migrations
- Environment switching (dev, staging, production)
- Tenant isolation

See the [Multi-Tenancy Guide](multi-tenancy-guide.md) for complete documentation.

### Tool Categories

| Category | Tools | Use Cases |
|----------|-------|-----------|
| **Multi-Tenancy Tools** | 4 | Database management, connection testing, resolution |
| **Core Data Operations** | 7 | Basic CRUD, queries, backups |
| **Indexing & Query Analysis** | 4 | Performance optimization, query profiling |
| **Validation & Bulk Operations** | 4 | Data integrity, batch processing |
| **Schema Management** | 2 | JSON Schema validation |
| **Enhanced Query Tools** | 2 | Query building, profiling |
| **Basic Graph Operations** | 7 | Graph creation, traversal, shortest path |
| **Advanced Graph Management** | 5 | Graph backup/restore, integrity validation, analytics |
| **Tool Aliases** | 2 | Convenience aliases for common operations |
| **Health & Status** | 1 | Server health checks |

---

## Multi-Tenancy Tools (4)

Tools for managing multiple databases, switching contexts, and testing connections. See the [Multi-Tenancy Guide](multi-tenancy-guide.md) for complete usage patterns.

### arango_set_focused_database

Set the focused database for the current session. All subsequent tool calls will use this database unless overridden by the `database` parameter. You can also unset the focused database to revert to default database resolution.

**Parameters:**
- `database` (string, optional) - Database key from configuration. Pass `null` or empty string (`""`) to unset the focused database.

**Returns:**
- `success` (boolean) - Whether the operation succeeded
- `focused_database` (string|null) - The focused database key (or `null` if unset)
- `session_id` (string) - Session identifier
- `message` (string) - Success message
- `fallback_database` (string|null) - Database that will be used after unsetting (only present when unsetting)

**Example 1: Setting a focused database**
```json
{
  "database": "staging"
}
```

**Result:**
```json
{
  "success": true,
  "focused_database": "staging",
  "session_id": "stdio",
  "message": "Focused database set to 'staging'"
}
```

**Example 2: Unsetting the focused database**
```json
{
  "database": null
}
```

**Result:**
```json
{
  "success": true,
  "focused_database": null,
  "session_id": "stdio",
  "message": "Focused database has been unset. Database resolution will fall back to default priority levels (will use 'production')",
  "fallback_database": "production"
}
```

**Use Cases:**
- Switch between development, staging, and production environments
- Set database context at the start of a workflow
- Avoid repeating database parameter in multiple tool calls
- Unset focused database to revert to default resolution (e.g., after completing a workflow)

---

### arango_get_focused_database

Get the currently focused database for the session.

**Parameters:** None

**Returns:**
- `focused_database` (string|null) - Currently focused database key
- `is_set` (boolean) - Whether a focused database is set

**Example:**
```json
{}
```

**Result:**
```json
{
  "focused_database": "staging",
  "is_set": true
}
```

**Use Cases:**
- Verify which database will be used for operations
- Check session state before critical operations
- Debugging database resolution issues

---

### arango_list_available_databases

List all configured databases from the YAML configuration.

**Parameters:** None

**Returns:**
- `databases` (array) - List of database configurations
- `count` (number) - Number of configured databases
- `default_database` (string|null) - Default database from configuration

**Example:**
```json
{}
```

**Result:**
```json
{
  "databases": [
    {
      "key": "production",
      "url": "http://localhost:8529",
      "database": "myapp_prod",
      "username": "admin",
      "timeout": 60.0,
      "description": "Production database"
    },
    {
      "key": "staging",
      "url": "http://staging:8529",
      "database": "myapp_staging",
      "username": "admin",
      "timeout": 30.0,
      "description": "Staging database"
    }
  ],
  "count": 2,
  "default_database": "production"
}
```

**Use Cases:**
- Discover available databases
- Verify configuration before operations
- Display database options to users

---

### arango_get_database_resolution

Show the database resolution algorithm and current state. Explains which database will be used based on the 6-level resolution order.

**Parameters:** None

**Returns:**
- `focused_database` (string|null) - Currently focused database
- `config_default` (string|null) - Default from YAML configuration
- `env_default` (string|null) - Default from ARANGO_DB environment variable
- `first_configured` (string|null) - First database in configuration
- `fallback` (string) - Fallback database (_system)
- `resolution_order` (array) - Ordered list of resolution steps
- `current_database` (string) - Database that will be used

**Example:**
```json
{}
```

**Result:**
```json
{
  "focused_database": "staging",
  "config_default": "production",
  "env_default": null,
  "first_configured": "production",
  "fallback": "_system",
  "resolution_order": [
    "1. Tool argument (database parameter)",
    "2. Focused database (session state): staging",
    "3. Config default (from YAML): production",
    "4. Environment variable (ARANGO_DB): Not set",
    "5. First configured database: production",
    "6. Fallback to '_system'"
  ],
  "current_database": "staging"
}
```

**Use Cases:**
- Understand which database will be used
- Debug unexpected database selection
- Verify resolution logic before critical operations
- Educational tool for understanding multi-tenancy

---

### arango_database_status

Get comprehensive connection status for all configured databases, showing which databases are accessible, their versions, and which database is currently focused.

**Parameters:** None

**Returns:**
- `summary` (object) - Quick overview of database status
  - `total` (number) - Total number of configured databases
  - `connected` (number) - Number of successfully connected databases
  - `failed` (number) - Number of failed connections
  - `focused_database` (string | null) - Currently focused database key
- `databases` (array) - Detailed status for each database
  - `key` (string) - Database configuration key
  - `url` (string) - Database URL
  - `database` (string) - Database name
  - `username` (string) - Username for connection
  - `is_focused` (boolean) - Whether this is the focused database
  - `status` (string) - Connection status ("connected" or "error")
  - `version` (string, optional) - ArangoDB version if connected
  - `error` (string, optional) - Error message if connection failed
- `session_id` (string) - Current session identifier

**Example:**
```json
{}
```

**Result:**
```json
{
  "summary": {
    "total": 3,
    "connected": 2,
    "failed": 1,
    "focused_database": "production"
  },
  "databases": [
    {
      "key": "production",
      "url": "http://localhost:8529",
      "database": "prod_db",
      "username": "admin",
      "is_focused": true,
      "status": "connected",
      "version": "3.11.0"
    },
    {
      "key": "staging",
      "url": "http://localhost:8530",
      "database": "staging_db",
      "username": "admin",
      "is_focused": false,
      "status": "connected",
      "version": "3.10.5"
    },
    {
      "key": "development",
      "url": "http://localhost:8531",
      "database": "dev_db",
      "username": "admin",
      "is_focused": false,
      "status": "error",
      "error": "Connection refused"
    }
  ],
  "session_id": "stdio"
}
```

**Use Cases:**
- Get comprehensive overview of all database connections
- Verify which databases are accessible
- Check which database is currently focused
- Troubleshoot connection issues across multiple databases
- Health checks for multi-database deployments
- Monitor database availability

---

## Core Data Operations (7)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_query

Execute AQL (ArangoDB Query Language) queries with optional bind variables.

**Parameters:**
- `query` (string, required) - AQL query string
- `bind_vars` (object, optional) - Bind variables for parameterized queries
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Array of result documents

**Example:**
```json
{
  "query": "FOR doc IN users FILTER doc.age > @minAge RETURN doc",
  "bind_vars": {"minAge": 18}
}
```

**Result:**
```json
[
  {"_key": "123", "_id": "users/123", "name": "Alice", "age": 25},
  {"_key": "456", "_id": "users/456", "name": "Bob", "age": 30}
]
```

**Use Cases:**
- Complex data retrieval
- Aggregations and analytics
- Graph traversals (when combined with graph syntax)
- Data transformations

**Best Practices:**
- Always use bind variables for dynamic values (prevents AQL injection)
- Test queries in ArangoDB web UI first (http://localhost:8529)
- Use `LIMIT` clause for large result sets
- Consider creating indexes for frequently filtered fields

---

### arango_list_collections

List all non-system collections in the database.

**Parameters:**
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Array of collection names (strings)

**Example:**
```json
{}
```

**Result:**
```json
["users", "products", "orders", "follows"]
```

**Use Cases:**
- Database exploration
- Validation before operations
- Dynamic collection discovery
- Backup preparation

---

### arango_insert

Insert a document into a collection. Stored schemas (`arango_create_schema`) are not enforced on insert; only `arango_validate_document` checks them.

**Parameters:**
- `collection` (string, required) - Collection name
- `document` (object, required) - Document to insert
- `return_new` (boolean, optional, default: true) - Return inserted document
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Inserted document with `_key`, `_id`, `_rev` fields

**Example:**
```json
{
  "collection": "users",
  "document": {"name": "Alice", "email": "alice@example.com", "age": 25}
}
```

**Result:**
```json
{
  "_key": "123456",
  "_id": "users/123456",
  "_rev": "_abc123def",
  "name": "Alice",
  "email": "alice@example.com",
  "age": 25
}
```

**Use Cases:**
- Adding new records
- Creating vertices in graphs
- Inserting test data
- User registration

**Best Practices:**
- Let ArangoDB generate `_key` automatically (unless you need specific keys)
- Use `arango_insert_with_validation` for documents with references
- Consider `arango_bulk_insert` for multiple documents

---

### arango_update

Update an existing document by key.

**Parameters:**
- `collection` (string, required) - Collection name
- `key` (string, required) - Document key
- `document` (object, required) - Fields to update (partial update)
- `return_new` (boolean, optional, default: true) - Return updated document
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Updated document with new `_rev`

**Example:**
```json
{
  "collection": "users",
  "key": "123456",
  "document": {"age": 26, "updated_at": "2024-01-01T12:00:00Z"}
}
```

**Result:**
```json
{
  "_key": "123456",
  "_id": "users/123456",
  "_rev": "_xyz789ghi",
  "name": "Alice",
  "email": "alice@example.com",
  "age": 26,
  "updated_at": "2024-01-01T12:00:00Z"
}
```

**Use Cases:**
- Modifying existing records
- Updating user profiles
- Incrementing counters
- Timestamping changes

**Best Practices:**
- Only include fields to update (partial updates are more efficient)
- Use `arango_bulk_update` for multiple documents
- Consider using AQL `UPDATE` for complex conditional updates

---

### arango_remove

Remove a document by key from a collection.

**Parameters:**
- `collection` (string, required) - Collection name
- `key` (string, required) - Document key to remove
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Confirmation object with removed document metadata

**Example:**
```json
{
  "collection": "users",
  "key": "123456"
}
```

**Result:**
```json
{
  "_key": "123456",
  "_id": "users/123456",
  "_rev": "_xyz789ghi"
}
```

**Use Cases:**
- Deleting records
- Removing test data
- User account deletion
- Data cleanup

**Best Practices:**
- Verify document exists before removal
- Consider soft deletes (update with `deleted: true`) for audit trails
- Use AQL `REMOVE` for conditional or bulk deletions

---

### arango_create_collection

Create a new collection, or get it if the name exists. An existing collection is returned as-is, even if its type differs from the requested one.

**Parameters:**
- `name` (string, required) - Collection name
- `type` (string, optional, default: "document") - Collection type: "document" or "edge"
- `wait_for_sync` (boolean, optional, default: false) - Synchronous writes
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Collection properties object

**Example:**
```json
{
  "name": "products",
  "type": "document",
  "wait_for_sync": false
}
```

**Result:**
```json
{
  "name": "products",
  "type": "document",
  "waitForSync": false
}
```

**Use Cases:**
- Database initialization
- Dynamic collection creation
- Graph setup (edge collections)
- Test environment preparation

**Best Practices:**
- Use `type: "edge"` for graph relationships
- Set `wait_for_sync: true` for critical data (slower but safer)
- Check if collection exists first with `arango_list_collections`

---

### arango_backup

Export database collections and documents to JSON files.

**Parameters:**
- `output_dir` (string, optional) - Directory for backup files (auto-generated if not provided)
- `collections` (array of strings, optional) - Specific collections to backup (all if not provided)
- `include_system` (boolean, optional, default: false) - Include system collections
- `doc_limit` (integer, optional) - Limit documents per collection
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Backup report with file paths and document counts

**Example:**
```json
{
  "output_dir": "/tmp/db_backup",
  "collections": ["users", "products"],
  "include_system": false
}
```

**Result:**
```json
{
  "output_dir": "/tmp/db_backup",
  "written": [
    {"collection": "users", "count": 1000, "path": "/tmp/db_backup/users.json"},
    {"collection": "products", "count": 500, "path": "/tmp/db_backup/products.json"}
  ],
  "total_collections": 2,
  "successful_collections": 2,
  "total_documents": 1500,
  "errors": [],
  "error_count": 0
}
```

A collection that fails to export stays in `written` with `error`, `code` and `severity`, and is repeated in `errors`. `total_collections` counts failed collections too. See [Error Responses](#error-responses).

**Use Cases:**
- Database backups before major changes
- Data migration between environments
- Creating test datasets
- Disaster recovery preparation

**Best Practices:**
- Use `doc_limit` for large collections to avoid memory issues
- Exclude system collections unless specifically needed
- Verify backup integrity before relying on it
- Store backups in secure, accessible locations

---

## Indexing & Query Analysis (4)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_list_indexes

List all indexes for a collection.

**Parameters:**
- `collection` (string, required) - Collection name
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Array of index objects with type, fields, and properties

**Example:**
```json
{"collection": "users"}
```

**Result:**
```json
[
  {"id": "users/0", "type": "primary", "fields": ["_key"], "unique": true},
  {"id": "users/123", "type": "hash", "fields": ["email"], "unique": true}
]
```

---

### arango_create_index

Create an index on a collection.

**Parameters:**
- `collection` (string, required) - Collection name
- `type` (string, required) - Index type: "persistent", "hash", "skiplist", "ttl", "fulltext", "geo"
- `fields` (array of strings, required) - Fields to index
- `unique` (boolean, optional, default: false) - Unique constraint
- `sparse` (boolean, optional, default: false) - Sparse index (skip null values)
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Created index object

**Example:**
```json
{
  "collection": "users",
  "type": "hash",
  "fields": ["email"],
  "unique": true
}
```

**Use Cases:**
- Query performance optimization
- Enforcing uniqueness constraints
- Full-text search setup
- Geospatial queries

---

### arango_delete_index

Delete an index by ID or name.

**Parameters:**
- `collection` (string, required) - Collection name
- `index_id` (string, optional) - Index ID (e.g., "users/123")
- `index_name` (string, optional) - Index name
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Confirmation object

---

### arango_explain_query

Explain AQL query execution plan.

**Parameters:**
- `query` (string, required) - AQL query
- `bind_vars` (object, optional) - Bind variables
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Query execution plan, warnings, and statistics

**Use Cases:**
- Query optimization
- Performance troubleshooting
- Index usage verification

---

## Validation & Bulk Operations (4)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_validate_references

Validate that reference fields point to existing documents.

**Warning:** with `fix_invalid: true`, documents that have invalid references are **deleted** (destructive, irreversible). The default (`false`) only reports.

**Parameters:**
- `collection` (string, required) - Collection to validate
- `reference_fields` (array of objects, required) - Reference field definitions
  - `field` (string) - Field name
  - `target_collection` (string) - Target collection
- `fix_invalid` (boolean, optional, default: false) - If true, DELETES documents with invalid references
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- `total_checked`, `invalid_count` (true total), `invalid_documents` (at most 100), `validation_passed` / `valid`
- `error_count` (equals `invalid_count`), `returned_count` (length of `invalid_documents`), `truncated` (true when more than 100 were found)
- Each entry in `invalid_documents` carries `error`, `code` (`document.invalid_references`) and `severity`

**Example:**
```json
{
  "collection": "orders",
  "reference_fields": [
    {"field": "user_id", "target_collection": "users"},
    {"field": "product_id", "target_collection": "products"}
  ]
}
```

---

### arango_insert_with_validation

Insert document after validating references.

**Parameters:**
- `collection` (string, required) - Collection name
- `document` (object, required) - Document to insert
- `reference_fields` (array of objects, required) - Reference field definitions
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Inserted document or validation error

---

### arango_bulk_insert

Batch insert multiple documents.

**Parameters:**
- `collection` (string, required) - Collection name
- `documents` (array of objects, required) - Documents to insert
- `validate_refs` (boolean, optional) - Currently a no-op: accepted but ignored
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- `total_documents`, `inserted_count`, `error_count`, `success_rate`, `inserted_ids`
- `errors`: one entry per failed batch (`batch_start`, `batch_size`, `error`, `code`, `severity`)
- Top-level `severity` and `alert` appear when a batch failed with a service code

**Known limitation (fix tracked for 0.6.1):** per-document failures that python-arango returns inline (for example unique-key conflicts) are counted as inserted. `error_count` can be 0 and `success_rate` 1.0 while documents failed; `inserted_ids` is then shorter than `inserted_count`. Compare `len(inserted_ids)` with `total_documents`.

**Example:**
```json
{
  "collection": "users",
  "documents": [
    {"name": "Alice", "age": 25},
    {"name": "Bob", "age": 30},
    {"name": "Charlie", "age": 35}
  ]
}
```

**Result:**
```json
{
  "total_documents": 3,
  "inserted_count": 3,
  "error_count": 0,
  "errors": [],
  "inserted_ids": ["users/101", "users/102", "users/103"],
  "success_rate": 1.0
}
```

---

### arango_bulk_update

Batch update multiple documents by key.

**Parameters:**
- `collection` (string, required) - Collection name
- `updates` (array of objects, required) - Update operations
  - `key` (string) - Document key
  - `document` (object) - Fields to update
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- `total_documents`, `updated_count`, `error_count`, `success_rate`, `errors` (same shape as `arango_bulk_insert`)
- The same inline-failure limitation as `arango_bulk_insert` applies (fix tracked for 0.6.1)

---

## Schema Management (2)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_create_schema

Create or update a named JSON Schema. The schema is checked only by `arango_validate_document`; inserts (`arango_insert`, `arango_bulk_insert`) do not enforce it.

**Parameters:**
- `schema_name` (string, required) - Schema identifier
- `schema` (object, required) - JSON Schema definition
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Confirmation with schema name

**Example:**
```json
{
  "schema_name": "user_schema",
  "schema": {
    "type": "object",
    "properties": {
      "name": {"type": "string"},
      "age": {"type": "integer", "minimum": 0}
    },
    "required": ["name", "age"]
  }
}
```

---

### arango_validate_document

Validate a document against a stored or inline schema.

**Parameters:**
- `document` (object, required) - Document to validate
- `schema_name` (string, optional) - Stored schema name
- `schema` (object, optional) - Inline JSON Schema
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Validation result with errors (if any)

---

## Enhanced Query Tools (2)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_query_builder

Build and execute simple AQL queries from structured filters.

**Parameters:**
- `collection` (string, required) - Collection to query
- `filters` (object, optional) - Field filters
- `sort` (object, optional) - Sort specification
- `limit` (integer, optional) - Result limit
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Example:**
```json
{
  "collection": "users",
  "filters": {"age": {"$gt": 18}},
  "sort": {"age": "DESC"},
  "limit": 10
}
```

---

### arango_query_profile

Explain the query plan with cost estimates. Does not execute the query, so no runtime execution statistics are returned.

**Parameters:**
- `query` (string, required) - AQL query
- `bind_vars` (object, optional) - Bind variables
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Execution plan with cost estimates, and optimization suggestions

---

## Basic Graph Operations (7)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_create_graph

Create a named graph with edge definitions, or get it if the name exists. For an existing graph the response echoes the requested edge definitions, not the stored ones.

**Parameters:**
- `name` (string, required) - Graph name
- `edge_definitions` (array of objects, required) - Edge definitions
  - `collection` (string) - Edge collection name
  - `from` (array of strings) - Source vertex collections
  - `to` (array of strings) - Target vertex collections
- `orphan_collections` (array of strings, optional) - Vertex collections without edges
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Graph object with name and edge definitions

**Example:**
```json
{
  "name": "social_network",
  "edge_definitions": [
    {
      "collection": "follows",
      "from": ["users"],
      "to": ["users"]
    }
  ]
}
```

**Use Cases:**
- Social networks (users, follows, likes)
- Dependency graphs (modules, imports)
- Knowledge graphs (entities, relationships)
- Organizational hierarchies

---

### arango_add_edge

Insert an edge between two vertices.

**Parameters:**
- `collection` (string, required) - Edge collection name
- `from` (string, required) - Source vertex ID (e.g., "users/123")
- `to` (string, required) - Target vertex ID (e.g., "users/456")
- `attributes` (object, optional) - Additional edge attributes
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Inserted edge with `_key`, `_id`, `_rev`, `_from`, `_to`

**Example:**
```json
{
  "collection": "follows",
  "from": "users/alice",
  "to": "users/bob",
  "attributes": {"since": "2024-01-01", "weight": 1.0}
}
```

---

### arango_traverse

Traverse a graph from a start vertex.

**Parameters:**
- `start_vertex` (string, required) - Starting vertex ID
- `graph_name` (string, optional) - Named graph to traverse
- `edge_collection` (string, optional) - Edge collection (if not using named graph)
- `direction` (string, optional, default: "outbound") - "outbound", "inbound", or "any"
- `min_depth` (integer, optional, default: 1) - Minimum traversal depth
- `max_depth` (integer, optional, default: 1) - Maximum traversal depth
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Array of visited vertices and edges

**Example:**
```json
{
  "start_vertex": "users/alice",
  "graph_name": "social_network",
  "direction": "outbound",
  "max_depth": 2
}
```

**Use Cases:**
- Finding friends of friends
- Dependency resolution
- Reachability analysis
- Network exploration

---

### arango_shortest_path

Compute shortest path between two vertices.

**Parameters:**
- `start_vertex` (string, required) - Starting vertex ID
- `target_vertex` (string, required) - Target vertex ID
- `graph_name` (string, optional) - Named graph
- `edge_collection` (string, optional) - Edge collection (if not using named graph)
- `direction` (string, optional, default: "outbound") - Traversal direction
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Path object with vertices and edges

**Example:**
```json
{
  "start_vertex": "users/alice",
  "target_vertex": "users/charlie",
  "graph_name": "social_network"
}
```

**Result:**
```json
{
  "vertices": [
    {"_id": "users/alice", "name": "Alice"},
    {"_id": "users/bob", "name": "Bob"},
    {"_id": "users/charlie", "name": "Charlie"}
  ],
  "edges": [
    {"_id": "follows/1", "_from": "users/alice", "_to": "users/bob"},
    {"_id": "follows/2", "_from": "users/bob", "_to": "users/charlie"}
  ],
  "distance": 2
}
```

---

### arango_list_graphs

List all named graphs in the database.

**Parameters:**
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Array of graph names

**Example:**
```json
{}
```

**Result:**
```json
["social_network", "dependency_graph", "knowledge_graph"]
```

---

### arango_add_vertex_collection

Add a vertex collection to an existing graph.

**Parameters:**
- `graph_name` (string, required) - Graph name
- `collection` (string, required) - Vertex collection to add
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Updated graph object

---

### arango_add_edge_definition

Add an edge definition to an existing graph.

**Parameters:**
- `graph_name` (string, required) - Graph name
- `edge_definition` (object, required) - Edge definition
  - `collection` (string) - Edge collection name
  - `from` (array of strings) - Source vertex collections
  - `to` (array of strings) - Target vertex collections
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Updated graph object

---

## Advanced Graph Management (5)

**Note:** All tools in this category support the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_backup_graph

Export complete graph structure including vertices, edges, and metadata.

**Parameters:**
- `graph_name` (string, required) - Name of the graph to backup
- `output_dir` (string, optional) - Directory for backup files (auto-generated if not provided)
- `include_metadata` (boolean, optional, default: true) - Include graph metadata
- `doc_limit` (integer, optional) - Limit documents per collection
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Backup report with file paths and counts

**Example:**
```json
{
  "graph_name": "social_network",
  "output_dir": "/tmp/graph_backup",
  "include_metadata": true
}
```

**Result:**
```json
{
  "graph_name": "social_network",
  "output_dir": "/tmp/graph_backup",
  "vertex_files": [{"collection": "users", "count": 1000, "file": "vertices/users.json"}],
  "edge_files": [{"collection": "follows", "count": 2500, "file": "edges/follows.json"}],
  "total_vertex_collections": 1,
  "total_edge_collections": 1,
  "total_documents": 3500,
  "metadata_included": true
}
```

---

### arango_restore_graph

Import graph data with referential integrity validation.

**Parameters:**
- `input_dir` (string, required) - Directory containing graph backup files
- `graph_name` (string, optional) - Name for restored graph (uses original if not provided)
- `conflict_resolution` (string, optional, default: "error") - "skip", "overwrite", or "error"
- `validate_integrity` (boolean, optional, default: true) - Validate referential integrity
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Restore report with success/error counts

---

### arango_backup_named_graphs

Backup graph definitions from _graphs system collection.

**Parameters:**
- `output_file` (string, optional) - Output JSON file path
- `graph_names` (array of strings, optional) - Specific graphs to backup
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Backup report with file path and graph count

---

### arango_validate_graph_integrity

Verify graph consistency and find orphaned edges.

**Parameters:**
- `graph_name` (string, optional) - Specific graph to validate (all if not provided)
- `check_orphaned_edges` (boolean, optional, default: true) - Check for edges with missing vertices
- `check_constraints` (boolean, optional, default: true) - Validate graph constraints
- `return_details` (boolean, optional, default: false) - Return detailed violation information
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Validation report with orphaned edges and constraint violations

**Example:**
```json
{
  "graph_name": "social_network",
  "check_orphaned_edges": true,
  "return_details": true
}
```

**Result:**
```json
{
  "valid": false,
  "graphs_checked": 1,
  "total_orphaned_edges": 5,
  "total_constraint_violations": 0,
  "results": [{
    "graph_name": "social_network",
    "valid": false,
    "orphaned_edges_count": 5,
    "orphaned_edges": [{"_id": "follows/123", "_from": "users/deleted", "_to": "users/456"}]
  }],
  "summary": "Checked 1 graphs: 5 orphaned edges, 0 violations"
}
```

---

### arango_graph_statistics

Generate comprehensive graph analytics.

**Parameters:**
- `graph_name` (string, optional) - Specific graph to analyze (all if not provided)
- `include_degree_distribution` (boolean, optional, default: true) - Calculate degree distribution
- `include_connectivity` (boolean, optional, default: true) - Calculate connectivity metrics
- `sample_size` (integer, optional, minimum: 100) - Sample size for connectivity analysis
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Graph statistics including vertex/edge counts, degree distribution, connectivity metrics

**Example:**
```json
{
  "graph_name": "social_network",
  "include_degree_distribution": true,
  "include_connectivity": true,
  "sample_size": 100
}
```

**Result:**
```json
{
  "graphs_analyzed": 1,
  "statistics": [{
    "graph_name": "social_network",
    "vertex_collections": ["users"],
    "edge_collections": ["follows"],
    "total_vertices": 1000,
    "total_edges": 2500,
    "density": 0.0025,
    "out_degree_distribution": [{"degree": 1, "frequency": 300}, {"degree": 2, "frequency": 250}],
    "max_out_degree": 50,
    "avg_out_degree": 2.5,
    "connectivity_sample_size": 100,
    "avg_reachable_vertices": 125.5,
    "max_reachable_vertices": 800
  }],
  "analysis_timestamp": "2024-01-01T12:00:00"
}
```

---

## Tool Aliases (2)

### arango_graph_traversal

Alias for `arango_traverse`. Provides the same functionality with an alternative name for clarity in graph workflows.

**Parameters:** Same as `arango_traverse` (including `database` parameter)

---

### arango_add_vertex

Alias for `arango_insert`. Provides semantic clarity when inserting vertices in graph workflows.

**Parameters:** Same as `arango_insert` (including `database` parameter)

---

## Health & Status (1)

**Note:** This tool supports the optional `database` parameter for per-tool database override. See [Multi-Tenancy Guide](multi-tenancy-guide.md) for details.

### arango_database_status

Check database connectivity and return server information.

**Parameters:**
- `database` (string, optional) - Database override (see [Multi-Tenancy Guide](multi-tenancy-guide.md))

**Returns:**
- Database status object with connection info

**Example:**
```json
{}
```

**Result:**
```json
{
  "ok": true,
  "db": "mcp_arangodb_test",
  "user": "mcp_arangodb_user",
  "version": "3.11.0"
}
```

---

## Toolset

`tools/list` always returns the full tool registry of 38 tools; it does not depend on environment variables. The companion skill [`skills/arangodb-tool-usage/SKILL.md`](../../skills/arangodb-tool-usage/SKILL.md) maps tasks to tools and call sequences.

---

## Error Responses

A failed call returns a JSON object with these keys (all additive to `error` and `type`):

| Key | Meaning |
|-----|---------|
| `error` | Message. |
| `type` | Exception class name. |
| `code` | One of 17 error codes, for example `collection.not_found`, `db.unavailable`, `document.schema_violation`. |
| `severity` | `usage` (the call was wrong), `service` (the database is failing) or `server` (a bug or missing server component). |
| `code_chain` | The code, then its parents, ending at `internal.unexpected`. |
| `recovery` | Present for most codes: `fix` (advice), `next_tools` (list of `{tool, why}`, all registered tools), `escalate` (only when the user must be told). Absent for `db.operation_failed` and `internal.unexpected`. |
| `alert` | First key, present only for `service` severity: stop and tell the user. |

`isError` is not set; check for `code`. Batch tools (bulk insert/update, backup, restore, validation, `arango_database_status`) put `error`, `code` and `severity` on each failed item and report the count in `error_count`. A successful batch can carry top-level `severity` and `alert` without `code` when an item failed with a service code.

Example:
```json
{
  "error": "Database operation failed: [HTTP 404][ERR 1203] collection or view not found: users",
  "type": "ArangoError",
  "code": "collection.not_found",
  "severity": "usage",
  "code_chain": ["collection.not_found", "db.operation_failed", "internal.unexpected"],
  "recovery": {
    "fix": "The collection does not exist. List collections for the right name, or create it.",
    "next_tools": [
      {"tool": "arango_list_collections", "why": "Shows which collections exist, to find the right name."},
      {"tool": "arango_create_collection", "why": "Creates the missing collection when it should exist."}
    ]
  }
}
```

The code list, severity and recovery records are in `mcp_arangodb_async/errors.py` and `mcp_arangodb_async/recovery/recovery.yaml`. See [Troubleshooting](troubleshooting.md#reading-a-failed-tool-call) for how to act on them.

---

## Related Documentation
- [First Interaction Guide](../getting-started/first-interaction.md)
- [Codebase Analysis Example](../examples/codebase-analysis.md) - Advanced graph modeling patterns
- [Troubleshooting](troubleshooting.md)
