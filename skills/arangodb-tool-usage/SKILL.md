---
name: arangodb-tool-usage
description: How to pick and sequence the tools of the mcp-arangodb-async MCP server (the arango_* tools). Covers document/table patterns (collections, insert/update/remove, bulk operations, AQL queries with explain/profile/query builder, indexes, schemas and validation), graph patterns (named graphs, edge definitions, vertices and edges, traversal versus shortest path, when a graph beats joins, graph backup/restore, integrity validation, statistics) and multi-tenancy (focused database). Use whenever a task involves reading or modifying an ArangoDB database through these tools, or when unsure which arango_* tool fits a task.
---

# ArangoDB tool usage

All tools of the server are available from the start. This skill is the map
from a task to the tool that serves it, plus the call sequences that work.
Every tool takes an optional `database` argument (a configured database key)
that overrides the database for that single call; see section 6.

## Outline

1. Task to tool map
2. Document and table patterns
3. Querying with AQL
4. Indexes, schemas and validation
5. Graph patterns
6. Multi-tenancy: focused database
7. Reading a failed call

## 1. Task to tool map

| I want to... | Tool |
|---|---|
| See what collections exist | `arango_list_collections` |
| Create a document or edge collection | `arango_create_collection` |
| Add one document | `arango_insert` |
| Add one document after checking its references | `arango_insert_with_validation` |
| Add many documents | `arango_bulk_insert` |
| Change fields of one document | `arango_update` |
| Change many documents | `arango_bulk_update` |
| Delete one document | `arango_remove` |
| Run any AQL (read or write) | `arango_query` |
| Build a simple filter/sort/limit query without writing AQL | `arango_query_builder` |
| See the execution plan or index suggestions | `arango_explain_query` |
| Get plan, warnings and stats for a query without running it | `arango_query_profile` |
| Inspect, add or drop indexes | `arango_list_indexes`, `arango_create_index`, `arango_delete_index` |
| Store a JSON Schema and check documents against it | `arango_create_schema`, `arango_validate_document` |
| Find dangling references in a collection | `arango_validate_references` |
| Export collections to disk | `arango_backup` |
| Create a named graph | `arango_create_graph` |
| Extend a graph with a collection or relation | `arango_add_vertex_collection`, `arango_add_edge_definition` |
| Add a vertex or an edge | `arango_add_vertex` (or `arango_insert`), `arango_add_edge` |
| Explore the neighbourhood of a vertex | `arango_traverse` |
| Connect two known vertices | `arango_shortest_path` |
| List graphs | `arango_list_graphs` |
| Back up or restore graphs | `arango_backup_graph`, `arango_backup_named_graphs`, `arango_restore_graph` |
| Check a graph for orphaned edges and constraint violations | `arango_validate_graph_integrity` |
| Get degree and connectivity figures | `arango_graph_statistics` |
| Check connectivity to the server | `arango_database_status` |
| Choose, see or list databases | `arango_set_focused_database`, `arango_get_focused_database`, `arango_list_available_databases`, `arango_get_database_resolution` |

When two tools could serve, prefer the narrower one: a dedicated tool
validates its arguments and returns a stable shape, while `arango_query`
accepts anything and returns whatever the AQL returns.

## 2. Document and table patterns

Treat a document collection as a table and a document as a row. Documents are
free-form JSON; ArangoDB adds `_key`, `_id` (`collection/key`) and `_rev`.

### Create and inspect collections

```
arango_list_collections {}
arango_create_collection { "name": "users" }                       // type defaults to "document"
arango_create_collection { "name": "follows", "type": "edge" }     // edge collection, for graphs
```

`arango_create_collection` also accepts `waitForSync` (boolean). It is
idempotent: if the collection exists it returns the existing properties
(`name`, `type`, `waitForSync`) instead of failing, so check the returned
`type` when you needed an edge collection.

### Insert, update, remove one document

```
arango_insert { "collection": "users", "document": { "_key": "alice", "name": "Alice", "age": 31 } }
arango_update { "collection": "users", "key": "alice", "update": { "age": 32 } }
arango_remove { "collection": "users", "key": "alice" }
```

- Supply `_key` yourself when you need stable, human-readable ids; otherwise
  ArangoDB generates one and returns it.
- `arango_update` takes the document **key** (not `_id`) and a partial
  `update` object; fields not mentioned are kept.

### Insert with reference checks

When a field holds the `_id` of another document (for example `owner:
"users/alice"`), insert it through the validating variant so that dangling
references are caught:

```
arango_insert_with_validation {
  "collection": "orders",
  "document": { "owner": "users/alice", "total": 40 },
  "reference_fields": ["owner"]
}
```

To audit existing data instead, run
`arango_validate_references { "collection": "orders", "reference_fields": ["owner"] }`.
Its `fix_invalid` flag (default `false`) **deletes** the documents whose
references are invalid; leave it off until you have read the report of a
first run.

### Bulk operations

```
arango_bulk_insert {
  "collection": "users",
  "documents": [ { "name": "Bob" }, { "name": "Carol" } ],
  "batch_size": 1000,          // default
  "on_error": "continue",      // "stop" (default) | "continue" | "ignore"
  "validate_refs": false       // default; does not currently check references
}

arango_bulk_update {
  "collection": "users",
  "updates": [ { "key": "bob", "update": { "age": 40 } }, { "key": "carol", "update": { "age": 29 } } ],
  "on_error": "continue"
}
```

- Prefer bulk over a loop of single calls once you have more than a handful
  of documents: one round trip per batch instead of per document.
- Each `updates` item names its target with `key` and carries the changed
  fields under `update`.
- With `on_error: "stop"` the first failing batch ends the run; any other
  value (`continue`, `ignore`) moves on to the next batch. The result reports
  `inserted_count`, `error_count`, `errors` (per failed batch, not per
  document) and, for inserts, `inserted_ids`; a failed batch is not applied
  at all, so read the counts before retrying.
- `validate_refs` is accepted but does not check anything today. To verify
  references, run `arango_validate_references` after the load.
- For data too large for one call, split it yourself into several calls of a
  few thousand documents.

### Back up collections

```
arango_backup { "collections": ["users", "orders"], "output_dir": "./backups/2026-11" }
```

All arguments are optional: with none, every non-system collection is
written to a timestamped folder. `collection` (a single name) and `doc_limit`
(cap per collection) also exist. This exports collections; for graphs use
the graph backup tools in section 5.

## 3. Querying with AQL

`arango_query { "query": "...", "bind_vars": {...} }` runs any AQL. Always put
values in `bind_vars` (`@name`) instead of splicing them into the string;
collection names go in as `@@name`.

```
arango_query {
  "query": "FOR u IN users FILTER u.age >= @min SORT u.name LIMIT @n RETURN { name: u.name, age: u.age }",
  "bind_vars": { "min": 18, "n": 50 }
}
```

Joins are plain AQL, with a lookup per row:

```
arango_query {
  "query": "FOR o IN orders FOR u IN users FILTER u._key == o.user_key RETURN { order: o._key, user: u.name }"
}
```

Always add a `LIMIT` when exploring a collection of unknown size.

### Query builder

For a single collection with simple conditions, skip the AQL:

```
arango_query_builder {
  "collection": "users",
  "filters": [ { "field": "age", "op": ">=", "value": 18 } ],
  "sort": [ { "field": "name", "direction": "ASC" } ],
  "limit": 50,
  "return_fields": ["name", "age"]
}
```

`op` is one of `==`, `!=`, `<`, `<=`, `>`, `>=`, `IN`, `LIKE`. `direction` is
`ASC` or `DESC`. Anything with joins, grouping or graph steps needs
`arango_query`.

### Explain and profile

- `arango_explain_query { "query": "...", "bind_vars": {...} }` plans the
  query **without running it**. It reports whether indexes are used and, by
  default (`suggest_indexes: true`), proposes indexes. `max_plans` (default 1)
  asks for alternative plans.
- `arango_query_profile { "query": "...", "bind_vars": {...} }` returns the
  same family of output (`plans`, `warnings`, `stats`) without index
  suggestions. Like explain, it plans the query rather than executing it, so
  it is safe on write queries but gives estimates, not measured timings.

Usual loop for a slow query: explain, create the suggested index (section 4),
explain again to see the index picked up. To measure real timing, run the
query with `arango_query` and a `LIMIT`.

## 4. Indexes, schemas and validation

### Indexes

```
arango_list_indexes { "collection": "users" }
arango_create_index { "collection": "users", "type": "persistent", "fields": ["email"], "unique": true, "sparse": false }
arango_delete_index { "collection": "users", "id_or_name": "idx_email" }
```

- `type` is one of `persistent` (default), `hash`, `skiplist`, `ttl`,
  `fulltext`, `geo`. `persistent` is the general-purpose choice for equality
  and range filters and for sorting.
- Extra fields apply to specific types: `ttl` (or `expireAfter`) in seconds
  for `ttl`; `minLength` for `fulltext`; `geoJson` for `geo`.
- `name` gives the index a name you can later pass as `id_or_name`;
  `inBackground` avoids blocking writes on a large collection.
- A `unique` index on existing data fails if duplicates are present: query
  for duplicates first.
- Edge collections already have an index on `_from` and `_to`.

### Schemas and document validation

Schemas are JSON Schema draft-07. They are stored by this server under a name
and checked **on request**; the database itself does not enforce them on
insert.

```
arango_create_schema {
  "name": "user_v1",
  "collection": "users",
  "schema": { "type": "object", "required": ["name"], "properties": { "name": { "type": "string" }, "age": { "type": "integer", "minimum": 0 } } }
}

arango_validate_document { "collection": "users", "document": { "name": "Dan", "age": -1 }, "schema_name": "user_v1" }
```

`arango_validate_document` also accepts an inline `schema` instead of
`schema_name`. It answers `{ "valid": true }` or `{ "valid": false, "errors": [...] }`.
Validate first, then call `arango_insert`; the tools are not chained for you.

## 5. Graph patterns

ArangoDB stores a graph as ordinary collections: **vertex collections**
(documents) and **edge collections** (documents with `_from` and `_to`, both
`_id` values such as `users/alice`). A **named graph** is a registered
description of which edge collections connect which vertex collections.

### When a graph beats joins

Use a graph when the question is about relationships of unknown or variable
depth: "friends of friends", "everything this part depends on", "route from A
to B", "who is connected to whom". A join (section 3) is fine when the
relationship is a fixed, shallow key lookup, one level deep and known in
advance. Each extra join level means another nested `FOR` and another index
lookup written by hand; a traversal expresses any depth with one bound.
If you find yourself writing the same self-join three levels deep, model the
data as a graph.

### Create a graph

```
arango_create_graph {
  "name": "social",
  "edge_definitions": [
    { "edge_collection": "follows", "from_collections": ["users"], "to_collections": ["users"] },
    { "edge_collection": "wrote",   "from_collections": ["users"], "to_collections": ["posts"] }
  ],
  "create_collections": true       // default: create any missing vertex/edge collections
}
```

An edge definition says which vertex collections an edge collection may
connect (`from_collections` to `to_collections`). `arango_create_graph` is
idempotent: an existing graph of that name is returned, not recreated. Check
what exists with `arango_list_graphs {}`.

Grow an existing graph instead of recreating it:

```
arango_add_vertex_collection { "graph": "social", "collection": "tags" }
arango_add_edge_definition   { "graph": "social", "edge_collection": "tagged", "from_collections": ["posts"], "to_collections": ["tags"] }
```

### Add vertices and edges

A vertex is a document in a vertex collection:

```
arango_add_vertex { "collection": "users", "document": { "_key": "alice", "name": "Alice" } }
```

`arango_add_vertex` behaves exactly as `arango_insert` (same arguments);
use either. An edge needs the `_id` of both ends:

```
arango_add_edge { "collection": "follows", "from_id": "users/alice", "to_id": "users/bob", "attributes": { "since": 2024 } }
```

- `collection` is the **edge** collection; `attributes` is optional extra
  data stored on the edge (weights, dates, labels).
- Insert the vertices first. `from_id` and `to_id` are `collection/key`, not
  the bare key.
- To load many edges at once, `arango_bulk_insert` into the edge collection
  with documents that carry `_from` and `_to`.
- Direction matters: `follows` from alice to bob is an OUTBOUND edge for alice
  and an INBOUND edge for bob.

### Traverse, or find a shortest path

| Question | Tool |
|---|---|
| What is reachable from X within N hops? | `arango_traverse` |
| What is the shortest route from X to Y? | `arango_shortest_path` |
| Something no tool covers (filters on edges, weights, pattern matching) | `arango_query` with AQL `FOR v, e, p IN ... GRAPH`, see section 3 |

```
arango_traverse {
  "start_vertex": "users/alice",
  "direction": "OUTBOUND",          // "OUTBOUND" (default) | "INBOUND" | "ANY"
  "min_depth": 1,                   // default 1
  "max_depth": 2,                   // default 1
  "graph": "social",                // or: "edge_collections": ["follows"]
  "return_paths": false,            // true returns whole paths instead of {vertex, edge}
  "limit": 100
}
```

- Name the edges with **either** `graph` or `edge_collections`. If you give
  `graph`, the edge collections come from the graph and `edge_collections`
  is ignored. With neither, the call fails.
- `start_vertex` is a document `_id` (`users/alice`).
- Keep `max_depth` small and set `limit`: fan-out grows fast and a deep
  unbounded traversal over a dense graph is expensive.
- `arango_graph_traversal` is an alias of `arango_traverse` with identical
  arguments and behaviour; there is no reason to prefer it.

```
arango_shortest_path {
  "start_vertex": "users/alice",
  "end_vertex": "users/dave",
  "direction": "ANY",               // default "OUTBOUND"
  "graph": "social"                 // or "edge_collections": [...]
}
```

The result is `{ "found": false }` when no route exists, otherwise
`{ "found": true, "vertices": [...], "edges": [...] }` in path order. The
shortest path counts hops; it does not weigh edge attributes.
Use `arango_traverse` to enumerate a neighbourhood and `arango_shortest_path`
only to connect two specific vertices.

### Back up and restore graphs

```
arango_backup_graph { "graph_name": "social", "output_dir": "./graph_backups/social" }
arango_backup_named_graphs { "graph_names": ["social"], "output_file": "./graph_defs.json" }
arango_restore_graph { "input_dir": "./graph_backups/social", "graph_name": "social_copy", "conflict_resolution": "skip" }
```

- `arango_backup_graph` exports one graph completely: vertex and edge
  collections plus (with `include_metadata`, default `true`) the graph
  definition. `doc_limit` caps documents per collection and gives a partial
  backup; omit it for a full one.
- `arango_backup_named_graphs` saves only the **definitions** (which graphs
  exist and their edge definitions), not the documents. Combine it with plain
  `arango_backup` of the collections, or use `arango_backup_graph` per graph
  when you need the data too. Omit `graph_names` to include all graphs.
- `arango_restore_graph` reads a directory written by `arango_backup_graph`.
  `graph_name` restores under another name; `conflict_resolution` is `error`
  (default), `skip` or `overwrite`. Restore into a new name first when unsure
  what `overwrite` would replace. `validate_integrity` (default `true`)
  checks references during the import.
- These tools also accept camelCase aliases (`graphName`, `inputDir`,
  `outputDir`, ...); snake_case as shown above is enough.

### Validate and measure a graph

```
arango_validate_graph_integrity { "graph_name": "social", "return_details": true }
arango_graph_statistics         { "graph_name": "social", "per_collection_stats": true }
```

- `arango_validate_graph_integrity` is read-only. It looks for edges whose
  vertices are missing (`check_orphaned_edges`, default `true`) and for
  violations of the edge definitions (`check_constraints`, default `true`).
  `return_details` (default `false`) lists the offenders; first run without
  it to get counts, then with it. Omit `graph_name` to check every graph.
  Run it after a bulk edge load and after a restore.
- `arango_graph_statistics` is read-only. It reports sizes, degree
  distribution (`include_degree_distribution`) and connectivity
  (`include_connectivity`). On large graphs it samples; `sample_size` (at
  least 100) controls that, and `aggregate_collections` or
  `per_collection_stats` change how the figures are broken down. Use it to
  decide traversal depth and `limit` values before querying a graph you do
  not know.

### A typical graph session

1. `arango_list_graphs` and `arango_list_collections`: what exists?
2. `arango_create_graph` with the edge definitions (or extend with
   `arango_add_vertex_collection` / `arango_add_edge_definition`).
3. `arango_bulk_insert` vertices, then edges (documents with `_from`/`_to`),
   or single `arango_add_vertex` / `arango_add_edge` calls.
4. `arango_validate_graph_integrity`, then `arango_graph_statistics`.
5. `arango_traverse` / `arango_shortest_path` to answer questions.
6. `arango_backup_graph` before a risky change.

## 6. Multi-tenancy: focused database

The server can be configured with several databases, each under a key. Every
tool call runs against one of them. Which one is decided in priority order:

1. the `database` argument of that call;
2. the session's **focused database**;
3. the configured default database;
4. the `ARANGO_DB` environment variable;
5. the first configured database;
6. `_system`.

```
arango_list_available_databases {}                        // configured keys, with url and database name
arango_set_focused_database { "database": "tenant_a" }    // later calls use tenant_a
arango_get_focused_database {}
arango_get_database_resolution {}                         // which database would be used right now, and why
arango_set_focused_database { "database": "" }            // unset; fall back to levels 3-6
arango_database_status {}                                 // connectivity and version of every configured database
```

- Set the focus once at the start of work on a tenant instead of repeating
  `database` on every call; use the per-call `database` argument for one-off
  access to another tenant without moving the focus.
- The value is a **configured database key** from
  `arango_list_available_databases`, not necessarily the server-side
  database name.
- When results look like they came from the wrong data, call
  `arango_get_database_resolution` before anything else.
- `arango_set_focused_database` and `arango_get_focused_database` act on the
  current session only.

## 7. Reading a failed call

A failed call comes back as one JSON block. The original `error` text is
always there. Failures also carry these fields:

- `code`: what kind of failure it is, such as `collection.not_found`.
- `severity`: `usage` means the call itself was wrong (fix the arguments or
  the missing resource and retry); `service` means the database or access is
  the problem (check status, do not keep retrying); `server` means this MCP
  server is at fault (report it).
- `code_chain`: the code, then broader parent codes, ending at
  `internal.unexpected`. It shows the family a code belongs to.
- `recovery`: present only when the server has advice for this failure.
  - `fix`: a short instruction for this failure.
  - `next_tools`: tools worth calling next, each as `tool` plus `why`
    (what that call tells or does here). No arguments are given: build them
    from what you already know of the task, and read the tool's own schema.
  - `escalate`: when `true`, stop and report the failure to the user. If
    `next_tools` is also non-empty, try those first, and report if they do
    not resolve it.

No `recovery` means no advice exists; use `code` and `error` to decide.
Recovery is advice, never a command: confirm that a suggested call makes
sense for your task before running it.
