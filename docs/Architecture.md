# Kur Platform — Architecture Report

_Updated for as-built runtime at 2026-05-06 (UTC) — post hardening Round 2 + Round 3 (19 bugs fixed) + Round 4 (memory fix) + Round 5 (prompt hardening: intent classification, mandatory metric formula, composite metric search, Trino fallback)._

This document consolidates blueprint intent, as-built architecture, runtime behavior, operational usage, and severe gaps across the entire Kur codebase.

## 1. Executive Summary

- Kur is a `Trino-only`, `approval-first`, `local-first` text-to-SQL platform with dual role boundaries (`USER`, `ADMIN`).
- Runtime core: FastAPI + LangGraph + SQLite state, with optional multi-provider LLM routing and tool-assisted metadata orchestration.
- Infrastructure core: Trino query engine, PostgreSQL seeded dataset, Gravitino + official MCP server, Ollama runtime, Phoenix observability.
- Transport model: non-SSE browser API semantics externally (`fetch` POST streams), with server-side event stream production for progressive UX.
- Governance model: strict read-only SQL validation + approval gate before execution + result caching for replay/resume.
- Semantic grounding model: orchestrator enforces `search_business_metric` enrichment for data intents, then generator prioritizes metric formulas/caveats in SQL prompt.
- Sensitive data governance: ask responses propagate `requires_elevated_approval`, `policy_warning`, and `sensitive_columns` so frontend can render elevated approval UX.

## 2. Blueprint Alignment

- `docs/latest_blueprint.md`: current architecture truth-set for runtime/control-surface.
- `docs/frontend_blueprint.md`: frontend UX style and interaction baseline.
- This report crosswalks those documents with current code implementation and observed behavior.

## 3. High-Level System Topology

```mermaid
flowchart LR
    Browser[User/Admin Browser] -->|HTTP| UI[Nginx SPA: kur-ui]
    UI -->|/api proxy| API[FastAPI: kur-api]
    API --> AG[LangGraph Ask Graph]
    API --> EG[LangGraph Execute Graph]
    AG --> LLM[LLM Runtime Router]
    EG --> LLM
    API --> SQLITE[(SQLite state db)]
    API --> TRINO[Trino]
    API --> MCP[Gravitino MCP Server]
    MCP --> GRA[Gravitino]
    TRINO --> PG[(PostgreSQL retail seed)]
    API --> PHX[Phoenix OTEL]
```

## 4. Runtime Boundaries and Trust Zones

1. **Browser Zone** — Untrusted interaction layer; user prompts, admin configuration forms, local token storage.
2. **API Zone** — Policy enforcement layer; RBAC, SQL validation, orchestration invocation, stream shaping.
3. **Execution Zone** — Trino query execution against allowed catalogs/schemas only; no DDL/DML allowed by validator.
4. **Metadata Zone** — Gravitino + MCP metadata and semantic hints to improve SQL grounding.
5. **State Zone** — SQLite persistence for threads/messages/pending/execution results/checkpointing.
6. **Observability Zone** — Phoenix traces and runtime health projection for operational diagnostics.

## 5. API Surface

### 5.1 Auth
- `POST /api/auth/login`

### 5.2 Chat
- `GET /api/chat/history`
- `GET /api/chat/history/{thread_id}`
- `POST /api/chat/ask`
- `POST /api/chat/ask/stream`
- `POST /api/chat/execute`
- `POST /api/chat/execute/stream`
- `POST /api/chat/pending/{request_id}/skip`

### 5.3 Admin
- `GET /api/admin/health`
- `GET /api/admin/datasource/overview`
- `GET /api/admin/settings`
- `POST /api/admin/settings`
- `GET /api/admin/ollama/models`
- `GET /api/admin/semantic/load`
- `POST /api/admin/semantic/save`
- `POST /api/admin/semantic/reload`
- `GET /api/admin/external-links`

## 6. Ask/Execute Control Flow

```mermaid
sequenceDiagram
    participant U as User
    participant UI as kur-ui
    participant API as kur-api
    participant ASK as AskGraph
    participant EXE as ExecuteGraph
    participant T as Trino
    U->>UI: Ask question
    UI->>API: POST /chat/ask or /chat/ask/stream
    API->>ASK: orchestrator -> generator
    ASK-->>API: clarification or SQL+request_id
    API-->>UI: requires_approval + SQL
    U->>UI: Approve
    UI->>API: POST /chat/execute or /chat/execute/stream
    API->>EXE: execute_node -> judge_node
    EXE->>T: read-only SQL
    T-->>EXE: rows/columns
    EXE-->>API: answer + result payload
    API-->>UI: final result (with resume support)
```

## 7. LangGraph Architecture

- Ask graph state includes intent, clarification flags, SQL candidate, schema context, metric context, tool trace, and errors.
- Execute graph state includes request/thread linkage, SQL text, data rows/columns, summary answer, and errors.
- Orchestrator node performs tool-calling loop (**max 4 iterations**, context budget **24k chars**, tool call **dedup**, tool result cap **2000 chars**), normalizes JSON decisions, and handles fallback clarification.
- **Pre-check**: `orchestrator_node` runs `_looks_like_meta_chat(question)` **before** any LLM call. Questions matching conversation-history recall patterns ("bạn có nhớ", "câu hỏi đầu tiên", "session này", "so sánh với", etc.) are routed directly to `meta_chat_node`, skipping orchestrator LLM entirely.
- For `sql_query|schema_lookup` intents (not `clarification`), orchestrator always enriches with `search_business_metric`; metric hits can downshift clarification into SQL path when evidence is sufficient.
- **`meta_chat_node`** (new): receives full accumulated conversation history from LangGraph checkpoint state, calls a free-form LLM (no JSON constraint) with a system prompt instructing it to answer from history. Registered in Ask Graph with its own edge to `END`.
- Generator node builds SQL prompt from schema + metric context, validates SQL, retries once, and creates pending request.
- Execute graph reads pending request, executes SQL via Trino service, **persists results immediately after execution** (before judge node for crash safety), and generates judge summary.

## 8. SQL Safety Model

1. Single-statement requirement enforced by SQLGlot parse count check; `None` statements from `sqlglot.parse` are filtered before count to avoid false-positive multi-statement rejection.
2. AST-level blocklist for destructive classes (Delete/Drop/Update/Insert/Alter/Create/Merge/Command).
3. Keyword blocklist split by boundary sensitivity:
   - Tokens with clear trailing space (`DROP `, `DELETE `, `INSERT `, etc.) — substring match.
   - Ambiguous tokens (`BEGIN`, `COMMIT`, `ROLLBACK`) — word-boundary regex `re.search(r'\bTOKEN\b')` to prevent false-positive blocks on column names like `begin_time`, `commit_date`, `rollback_flag`.
4. EXPLAIN preflight before execution (SQL rstripped of trailing semicolons before EXPLAIN to prevent parse failures).
5. Execute path retries per configured `query_retry` and truncates returned rows to `max_rows`.
6. Ask path blocks profiling-heavy SQL patterns (`APPROX_DISTINCT`, `HISTOGRAM`, `TABLESAMPLE`, etc.) to keep flow KPI-focused before approval. Note: `SELECT DISTINCT` and `COUNT(DISTINCT ...)` are **allowed** as legitimate SQL constructs.
7. `qualify_sql_with_metadata` only does full AST round-trip (via `sqlglot`) when table qualification changes; when unchanged, SQL is only rstripped of trailing semicolons to avoid unintended dialect normalization.

## 9. LLM Routing and Provider Model

- Supports `llm_mode=unified|advanced`.
- Unified mode: one provider/model across orchestrator/generator/judge.
- Advanced mode: per-node provider/model mix-and-match.
- Providers: `ollama`, `openai`, `anthropic`, `gemini`, `groq`.
- Credentials are global keys stored in settings (`openai_api_key`, `anthropic_api_key`, `gemini_api_key`, `groq_api_key`).
- Ollama lifecycle policy enforces unload (`keep_alive=0`) **once after the entire tool-calling loop** (not per-iteration) using the resolved model name for correct unified/advanced mode behavior.

```mermaid
flowchart TD
    M[llm_mode] -->|unified| U[unified_provider + unified_model]
    M -->|advanced| A[per-node provider/model]
    A --> O[orchestrator_provider/model]
    A --> G[generator_provider/model]
    A --> J[judge_provider/model]
    U --> R[build_chat_model(node_role)]
    O --> R
    G --> R
    J --> R
```

## 10. State and Persistence

- SQLite schema tables: `threads`, `messages`, `pending_queries`, `execution_results`.
- Pragmas: `WAL`, `NORMAL` synchronous mode, `busy_timeout=5000` for concurrency resilience.
- Pending request lifecycle includes TTL expiration updates from `pending` to `expired`.
- Execution results are persisted **immediately after SQL execution** (before judge node) and reused for resume semantics in `/chat/execute` and `/chat/execute/stream`.
- Metadata JSON persistence now serializes non-native values via `default=str` to avoid Decimal serialization failure.
- **Conversation memory (Round 4 fix)**: `api.py` now sends only the **current user message** to LangGraph graph input (`messages: [{role:user, content:...}]`). LangGraph checkpoint (`AsyncSqliteSaver`) accumulates history via `operator.add` reducer across turns. SQLite `thread_service` messages table is used exclusively for UI history display (`GET /api/chat/history/{thread_id}`). This eliminates the previous double-memory bug where full history was pre-loaded from SQLite AND accumulated by LangGraph, causing exponential duplication and stale meta-chat responses.
- Settings use in-memory cache with 5-second TTL, invalidated on save, reducing disk I/O by >90% per request.

## 11. Metadata Stack (Gravitino + MCP + Semantic + Column Hints)

- MCP client uses streamable HTTP sessions with a **shared thread pool** (4 workers, reused across calls) and normalizes tool output into JSON or fallback text object.
- `_get_client()` factory instantiates `GravitinoMCPClient` per call (no singleton) so URL changes via admin settings take effect immediately.
- Metadata service supports official MCP naming (`get_list_of_catalogs`, `get_list_of_schemas`, `get_list_of_tables`, `get_table_metadata_details`) and legacy fallback tool names.
- Adapter strips metadata marked with `visibility=excluded` before returning to orchestration/judge path.
- Metadata schema cache (`_SCHEMA_CACHE`) uses a **TTL-based dict cache** (120s) replacing the old `lru_cache`; **empty column results are not cached** — prevents stale no-schema state if MCP was down at first fetch.
- Table index cache (`_TABLE_INDEX_CACHE`) also uses TTL 120s, reset by `clear_metadata_cache()` on admin reload.
- Semantic service persists metric YAML and metadata hints YAML with bootstrap defaults.
- **Column Hints Pipeline** (new in Round 3): `gravitino_metadata.yaml` stores per-column enum values and descriptions (e.g. `status: [paid, pending, cancelled]`). `generator_node` calls `_render_hints_context(candidates)` to load and filter relevant hints by bare table name, then injects as `hints_context` into `generate_sql_prompt`. Generator prompt instructs model to use exact enum values in WHERE clauses.
- `search_business_metric` uses fuzzy token/synonym scoring (diacritic-insensitive normalization) and ranks top hits instead of strict full-substring matching.

## 12. Frontend Runtime Architecture

- Single-file SPA runtime (`ui/app.js`) with route guard, auth state, chat state, admin state, and theme state.
- User workspace uses stream parser over `ReadableStream` for ask/execute progressive rendering.
- Admin portal uses tabbed cards for `datasource/health/settings/semantic/links` control surface.
- User experience now uses smart-scroll snapshots to reduce jitter during streaming.
- History sidebar supports grouped buckets (`Today/Yesterday/Earlier`) for compact thread navigation.
- Chat assistant cards render policy warning banner and elevated approval label when sensitive query policy is triggered.
- Semantic save flow triggers save -> reload -> reload admin data -> re-render so editor reflects latest canonical YAML.

```mermaid
stateDiagram-v2
    [*] --> Unauth
    Unauth --> Login: /login
    Login --> UserRoute: token role=USER
    Login --> AdminRoute: token role=ADMIN
    UserRoute --> ChatView
    AdminRoute --> AdminView
    ChatView --> StreamAsk: submit question
    StreamAsk --> PendingApproval: requires_approval
    StreamAsk --> Clarification: requires_clarification
    PendingApproval --> StreamExecute: approve
    StreamExecute --> ChatView: result or error
```

## 13. Infrastructure and Deployment

- Compose services: `kur-ui`, `kur-api`, `trino`, `postgres`, `ollama`, `gravitino`, `gravitino-mcp`, `phoenix`.
- Trino includes static catalogs (`memory`, `postgresql`) via mounted properties.
- PostgreSQL seed dataset mounts initialization SQL scripts for retail domain tables.
- Gravitino MCP service is explicitly configured with metalake `default` and internal MCP URL.
- UI Nginx sets no-cache headers for HTML/CSS/JS and disables proxy buffering for streaming endpoints.

## 14. Security and Governance

1. RBAC dependencies enforce admin-only endpoints under `/api/admin/*`.
2. JWT token issuance/verification and role extraction from configured users list.
3. Credentials masking on admin settings GET response (`••••` style); **masked values sent back in POST are silently ignored** to prevent accidental key overwrites.
4. Thread ownership enforcement: `save_message` verifies `user_id` matches thread owner before writing, preventing cross-user message injection.
5. Read-only SQL enforcement and approval-first execution policy reduce destructive risk.
6. PII masking for judge summary path via sensitive-column keyword heuristics.
7. Stream double-persist guard prevents duplicate assistant messages when errors occur after final result is ready.
8. CORS currently permissive (`*`) which is convenient for dev but risky for production exposure.

## 15. Operational Flows and Runbooks

1. **Bootstrap stack** — `docker compose up -d --build` and verify service health states.
2. **Bootstrap Gravitino** — Run `scripts/bootstrap_gravitino.py` to ensure metalake/catalog availability.
3. **Set model routing** — Use `/api/admin/settings` with unified or advanced mode and provider keys.
4. **Run smoke report** — Run `python3 scripts/e2e_smoke_report.py` and inspect `reports/e2e_smoke_report.md`.
5. **Recover ask failure** — Inspect provider readiness in `/api/admin/health` and verify configured model/key.
6. **Recover execute failure** — Inspect `pending_queries` status and `execution_results` payload for resume path.

## 16. Critical Gaps and Severe Risks

1. No rate limiting, abuse throttling, or quota controls on chat/admin endpoints.
2. No audit trail for admin setting changes (who changed what/when) beyond implicit state snapshots.
3. Auth users and passwords are static config-driven defaults; no secure identity provider integration.
4. Open CORS wildcard and no CSRF posture documented for browser + token flows.
5. Thread/message persistence uses single SQLite file; scale/concurrency limits for high-traffic workloads.
6. SQL validator is strong but still string-based in portions; dialect edge cases may bypass intent.
7. No robust migration/versioning framework for SQLite schema evolution.
8. Metadata layer still tightly coupled to naming assumptions of external MCP tool contracts.
9. Error handling in stream parser does not include incremental JSON framing recovery or backpressure metrics.
10. Frontend remains monolithic single JS file; maintainability risk increases with feature growth.
11. No explicit accessibility contract (keyboard map, aria labels, contrast checks) captured.
12. No integration tests for SSE ordering guarantees across browser/network variance.
13. No environment separation strategy documented for secrets rotation and provider credential scopes.
14. Gravitino catalog bootstrap handled by `kur-bootstrap` service in Compose; metalake/catalog checked and created before `kur-api` starts.
15. No service-level circuit breakers around external LLM providers; transient failures may cascade.
16. No persistent metrics backend for query latency/error rates beyond traces.
17. No request deduplication idempotency tokens for ask/execute endpoints.
18. No policy layer for SQL object allowlist/denylist by tenant or role granularity.
19. No guaranteed encryption-at-rest strategy for local state file and cached results.
20. No formal SLO/SLA definition for ask and execute pathways.

```mermaid
quadrantChart
    title Risk Heatmap (Impact vs Mitigation Readiness)
    x-axis Low Mitigation --> High Mitigation
    y-axis Low Impact --> High Impact
    quadrant-1 Watch
    quadrant-2 Prioritize
    quadrant-3 Deferred
    quadrant-4 Controlled
    CORS Wildcard: [0.2, 0.85]
    Static Credentials: [0.18, 0.9]
    SQLite Scale Limit: [0.3, 0.88]
    MCP Contract Drift: [0.35, 0.75]
    Stream Test Coverage Gap: [0.28, 0.72]
    SQL Guardrail Maturity: [0.7, 0.6]
```

## 17. Gap-to-Remediation Roadmap

1. **Phase A (Hardening)**: rate limiting, CORS tightening, credential policy, admin audit logs, health contract alerts
2. **Phase B (Reliability)**: SSE integration tests, idempotency keys, retry/circuit breaker policy, schema migration framework
3. **Phase C (Scalability)**: state store migration option, modular frontend split, query policy engine, multi-tenant controls
4. **Phase D (Governance)**: SLO dashboarding, security posture docs, secrets rotation playbooks, compliance logging

---

## 18. Agent Prompts Catalog

_Updated: Round 5 (prompt hardening) — 2026-05-06_

All prompts live in `agent/graph.py` (logic/rendering) and `app/services/llm_runtime.py` (string templates).

### 18.1 Orchestrator System Prompt

**Node**: `orchestrator_node` → `_run_orchestrator_agent()`
**File**: `agent/graph.py` — `SystemMessage` inside `_run_orchestrator_agent`
**LLM role**: Intent classification + tool-calling agent

**Purpose**: Classify user intent into one of 4 values and gather metadata via tools before producing a JSON decision.

**Output format** (strict JSON, no markdown):
```json
{
  "intent": "meta_chat|schema_lookup|sql_query|clarification",
  "requires_clarification": true|false,
  "clarification_question": "string",
  "assistant_response": "string",
  "candidate_tables": [{"table": "...", "columns": [...]}],
  "metric_hits": [...],
  "notes": "string"
}
```

**Key constraints**:
- `meta_chat`: analytical/opinion questions (tại sao ra số đó, nên dùng công thức nào, so sánh 2 cách tính, lịch sử hội thoại). → Only fill `assistant_response`, NO SQL tool calls.
- `schema_lookup`: questions about what catalogs/schemas/tables exist. → Call `list_catalogs` / `list_schemas` / `list_tables`.
- `sql_query`: needs real data. → Call `search_tables`, `get_table_schema`, `search_business_metric`.
- `clarification`: ONLY when BOTH measure AND scope are unclear simultaneously.
- If `metric_hits` non-empty → `requires_clarification=false`, `intent=sql_query`.
- If metric is clear (e.g., lợi nhuận gộp) but no entity filter → default ALL entities, do not ask back.
- Tool call deduplication: identical `(tool_name, args)` pairs are skipped in subsequent iterations.
- Max iterations: 4 (`_MAX_TOOL_ITERATIONS`). Context budget: 24,000 chars (`_CONVO_CHAR_BUDGET`).

**Available tools**: `list_catalogs`, `list_schemas`, `search_tables`, `list_tables`, `get_table_schema`, `get_schema`, `search_business_metric`, `search_column_hints`, `validate_trino_syntax`.

---

### 18.2 Generator Prompt

**Node**: `generator_node` → `_generate_sql_with_retry()`
**File**: `app/services/llm_runtime.py` — `generate_sql_prompt()`
**LLM role**: SQL generation (no tool calling)

**Purpose**: Produce a single read-only Trino SQL statement given schema context, metric hints, and conversation history.

**Input sections**:
- `Hội thoại`: last N turns of conversation for context
- `Gợi ý metric`: rendered metric hits from orchestrator (`_render_metric_context`)
- `Ngữ cảnh schema`: rendered schema context from orchestrator (`_render_schema_context`)
- `Column hints` (optional): enum values and descriptions from `gravitino_metadata.yaml`

**Key constraints**:
- Returns SQL only — no explanations, no markdown.
- Only `SELECT` statements; no DDL/DML.
- When `Gợi ý metric` is non-empty: **MANDATORY** use metric `formula` as aggregation expression. Cannot substitute with self-derived formula. Cannot use different tables for that metric.
- Metric `caveats` are mandatory: e.g., "bắt buộc JOIN order_items với products" must be applied.
- No `SELECT DISTINCT` unless question explicitly asks for unique values.
- No SELECT alias reuse in WHERE/ORDER BY of same SELECT level — use CTE/subquery.
- Trino date functions: `date_add('day', -90, current_date)` for 90-day rolling window.
- One retry pass if `validate_trino_syntax` returns failure; retry prompt includes previous SQL and validation error.

---

### 18.3 Recovery Prompt (Orchestrator Fallback)

**Node**: `orchestrator_node` fallback path → `_recover_orchestrator_without_tools()`
**File**: `agent/graph.py`
**LLM role**: Orchestrator intent classification without tool access

**Purpose**: When tool-calling fails (provider doesn't support tools, quota exceeded, parse error), recover a best-effort orchestrator decision using direct LLM inference with pre-fetched metadata.

**Input sections**:
- Full conversation context
- Pre-fetched candidate tables (from `_metadata_fallback_candidates`)
- Pre-fetched metric hits (from `semantic_service.search_business_metric`)
- Original error message

**Key constraints**: Same JSON output schema as orchestrator. No tool calls possible. Works with providers that don't support tool-calling (e.g., Ollama without function calling support).

---

### 18.4 Judge Prompt (Result Summarizer)

**Node**: `judge_node` → `_summarize_result()`
**File**: `app/services/llm_runtime.py` — `summarize_result_prompt()`
**LLM role**: Result interpretation (no tool calling)

**Purpose**: Produce a short, grounded natural language summary of SQL execution results.

**Input sections**:
- Original question
- Executed SQL
- Column names
- Masked data rows (PII-sensitive columns replaced with `****`)

**Key constraints**:
- Must base answer strictly on executed SQL and returned data. No inference beyond what the data shows.
- Absolutely no new SQL suggestions.
- Short — designed to fit in a chat bubble.
- Sensitive column masking applied upstream before this prompt receives data.

---

### 18.5 Meta-Chat Prompt

**Node**: `meta_chat_node`
**File**: `agent/graph.py` — `meta_chat_node()`
**LLM role**: Free-form conversational reply (no tool calling, no JSON output)

**Purpose**: Handle non-SQL questions — memory recall (what did I ask before?), analytical/opinion questions (why did we get two different numbers?), and session-context questions.

**Input**: Full LangGraph message history converted to LangChain message objects + system instruction.

**System instruction** (approximate):
> "Bạn là assistant đang trò chuyện với user. Dựa vào lịch sử hội thoại, hãy trả lời câu hỏi của user một cách chính xác, ngắn gọn. Nếu user hỏi về câu hỏi trước đó, hãy tìm và trích dẫn nội dung thực tế từ lịch sử. Không bịa thông tin ngoài lịch sử hội thoại."

**Key constraints**:
- Uses `get_simple_llm()` — unbound LLM without JSON output constraints.
- Answer grounded only in conversation history. Does not call metadata tools.
- Triggered by: (a) pre-check: 3 absolute phrases (`bạn có nhớ`, `tôi đã hỏi`, `tôi vừa hỏi`); (b) LLM orchestrator classifying `intent=meta_chat` for analytical/comparison questions.

---

### 18.6 Prompt Routing Summary

```
User question
    │
    ├─ _looks_like_meta_chat? (3 absolute hints only)
    │       └─ YES → meta_chat_node (free-form LLM)
    │
    └─ NO → orchestrator_node (LLM + tools, up to 4 iterations)
                │
                ├─ intent=sql_query → generator_node (SQL LLM) → judge_node (summary LLM)
                ├─ intent=meta_chat → meta_chat_node (free-form LLM)
                ├─ intent=schema_lookup → __end__ (orchestrator fills assistant_response via tools)
                └─ intent=clarification → __end__ (clarification_question returned to user)
```

---

## 19. Algorithms & Scoring Reference

### 19.1 Table Candidate Search — `metadata_service.find_candidate_tables()`

Token-based scoring against a local TTL-cached table index (120s TTL).

**Per table score:**
```
+4   if short_name is a substring of normalized question
+N   N = count of overlapping tokens between question tokens and table name tokens
+1   if table name starts with first question token
```
Returns top results sorted descending by score. Schema fetched for each match via `get_table_schema`.

---

### 19.2 Column-Level Table Search — `metadata_service.find_candidate_tables_by_columns()`

Scoring over column names of all known tables.

**Per column score (summed per table):**
```
+4   if normalized column name exactly matches a question token
+2N  N = count of overlapping tokens between column tokens and question tokens
+1   if any question token is a substring of column name
```
Returns top `limit=8` tables sorted by total column score.

---

### 19.3 Table Name Resolution — `metadata_service.resolve_table_name()`

Priority order:
1. If already fully qualified (`catalog.schema.table`) → return as-is.
2. Exact match (case-insensitive) on full name or short name → return if single match.
3. If multiple exact matches → return `sorted()[0]` (alphabetically first).
4. Fuzzy match (substring containment) → same tie-break rule.
5. No match → return `None`.

---

### 19.4 Semantic Metric Search — `semantic_service.search_business_metric()`

Multi-field scoring against metric name, description, and synonyms. Unicode-normalized, ASCII-folded.

**Per metric, per candidate field (name/description/synonym):**
```
+8   exact full match
+5   substring containment (query in field or field in query)
+2N  N = overlapping token count between query tokens and field tokens
+1   field starts with query string
```
Returns top 5 metrics by total score.

---

### 19.5 Metric Search Query Composition — `_get_composite_search_query()`

When the last user message is a short clarification reply (e.g., "tất cả sản phẩm"), metric search uses the concatenation of the last 3 user messages. This prevents losing metric context from earlier turns when the user is answering a clarification question.

```
search_query = " ".join([turn-3 user msg, turn-2 user msg, last user msg])
```

---

### 19.6 SQL Generation Pipeline

```
orchestrator_node
    → metric_hits + candidate_tables + schema_context
    → _generate_sql_with_retry()
        → generate_sql_prompt()   [LLM call #1]
        → validate_trino_syntax() [Trino EXPLAIN check]
        → if fail: retry_prompt   [LLM call #2 with error feedback]
    → qualify_sql_with_metadata() [sqlglot-based table qualification]
    → judge_node: summarize_result_prompt()
```

**SQL validation** (`trino_service.validate_read_only_sql`):
1. AST-level block on destructive statement types: `DELETE`, `DROP`, `UPDATE`, `INSERT`, `ALTER`, `CREATE`, `MERGE`, `COMMAND` (via sqlglot).
2. String-level denylist: `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `CREATE`, `TRUNCATE`, `EXEC`, `CALL`.
3. Trino `EXPLAIN` execution to validate syntax against live engine.

---

### 19.7 Sensitive Column Detection — `metadata_service.detect_sensitive_columns()`

Keyword substring match against column name (lowercased):

```
Sensitive keywords: email, phone, password, hash, card, token, secret, ssn
```

If any column in query result matches → `requires_elevated_approval=True`, `policy_warning` populated, result rows masked with `****` before reaching Judge prompt.

---

### 19.8 Metadata Fallback Strategy (Gravitino → Trino Direct)

When Gravitino MCP returns empty results:

| Function | MCP Tool | Trino Fallback |
|----------|----------|----------------|
| `list_catalogs()` | `get_list_of_catalogs` | `SHOW CATALOGS` |
| `list_schemas(catalog)` | `get_list_of_schemas` | `SHOW SCHEMAS IN "{catalog}"` |
| `list_tables()` | `get_list_of_tables` | `SHOW TABLES IN "{catalog}"."{schema}"` |
| `_cached_table_schema()` | `get_table_metadata_details` | `SELECT ... FROM information_schema.columns` |

Skip catalogs for table enumeration: `system`, `jmx`, `tpcds`, `tpch`, `memory` (noise/benchmark catalogs).


