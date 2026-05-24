# Kur Enterprise Blueprint (Implemented)

Updated: 2026-05-06 (post-hardening Round 2 + Round 3 + Round 4)
Status: Implemented baseline aligned with `docs/PLAN.md` + 11+8+3 bug hardening pass (Round 2 + Round 3 + Round 4)

## 0) Executive Snapshot
- Kur đang chạy theo định hướng `Trino-only`, `approval-first`, `local-first`.
- UI tách theo RBAC:
  - `/login`
  - `/chat/*` cho `USER` và `ADMIN`
  - `/admin/*` chỉ `ADMIN`
- Backend tách API theo domain:
  - `/api/auth/*`
  - `/api/chat/*`
  - `/api/admin/*`
- Ask/execute flow có persisted ownership (`user_id`, `thread_id`, `request_id`) trong SQLite.
- Streaming ask/execute dùng `POST + fetch + ReadableStream` qua SSE framing, không dùng `EventSource`.

## 1) Runtime Architecture

### 1.1 Frontend Platform
- Vanilla JS SPA, không build step ở runtime browser.
- Router client-side có route guard:
  - chưa auth -> `/login`
  - `USER` vào `/admin` -> redirect `/chat`
- User workspace và admin portal tách hẳn luồng UI.

### 1.2 Identity & RBAC
- Auth v1 bằng bearer token đơn giản.
- Role model:
  - `USER`
  - `ADMIN`
- `/api/admin/*` enforce `require_admin` (403 cho non-admin).

### 1.3 Backend (FastAPI + LangGraph)
- Ask graph: `orchestrator_node -> generator_node`.
- Execute graph: `execute_query_node -> judge_node`.
- Checkpointer: SQLite async saver cho graph state.
- `ask` chỉ chuẩn bị SQL + pending request, không execute.
- Với data intents (`sql_query`, `schema_lookup`), orchestrator luôn enrich bằng tool `search_business_metric` trước khi generator prompt được build. Intent `clarification` **không** trigger metric search.
- Nếu có metric hits thì orchestration ưu tiên SQL path (hạ clarification) để giữ semantic consistency.

### 1.4 State & Persistence
- SQLite tables:
  - `threads`
  - `messages`
  - `pending_queries`
  - `execution_results`
- PRAGMA enforce:
  - `journal_mode=WAL`
  - `busy_timeout`

### 1.5 Query + Metadata + LLM
- Query engine duy nhất: `Trino`.
- Metadata: Gravitino MCP adapter + semantic YAML.
- Metric retrieval: `search_business_metric` dùng fuzzy token/synonym scoring (không chỉ full-substring).
- Settings sử dụng in-memory cache 5s TTL, invalidate khi save — giảm >90% disk I/O.
- LLM runtime hỗ trợ routing độc lập theo node role:
  - `orchestrator_provider`, `orchestrator_model`
  - `generator_provider`, `generator_model`
  - `judge_provider`, `judge_model`
- Global credentials dùng chung, không nhập lặp:
  - `openai_api_key`
  - `anthropic_api_key`
  - `gemini_api_key`
  - `groq_api_key`
  - `ollama_url`

## 2) API Contract

### 2.1 Auth
- `POST /api/auth/login`

### 2.2 Chat Domain
- `GET /api/chat/history`
- `GET /api/chat/history/{thread_id}`
- `POST /api/chat/ask`
- `POST /api/chat/ask/stream`
- `POST /api/chat/execute`
- `POST /api/chat/execute/stream`
- `POST /api/chat/pending/{request_id}/skip`

### 2.3 Admin Domain
- `GET /api/admin/health`
- `GET /api/admin/datasource/overview`
- `GET /api/admin/settings`
- `POST /api/admin/settings`
- `GET /api/admin/ollama/models`
- `GET /api/admin/semantic/load`
- `POST /api/admin/semantic/save`
- `POST /api/admin/semantic/reload`
- `GET /api/admin/external-links`

## 3) Ask/Execute Flow

### 3.1 Ask (`/api/chat/ask`)
- Input: `question` + optional `thread_id`.
- Orchestrator có thể trả:
  - direct assistant response
  - clarification (`requires_clarification=true`)
  - SQL prepared (`requires_approval=true`, `request_id`)
- Generator persist pending request vào SQLite.
- Ask payload có thể kèm policy metadata:
  - `requires_elevated_approval`
  - `policy_warning`
  - `sensitive_columns`

### 3.2 Execute (`/api/chat/execute`, `/api/chat/execute/stream`)
- Chỉ execute request đang `pending` và thuộc đúng `user_id`.
- Status lifecycle: `pending -> running -> executed|failed|skipped|expired`.
- Kết quả execute được persist vào `execution_results` để resume/retry.
- Sync execute path có timeout end-to-end theo `query_timeout`.

### 3.3 Stream Resume Policy
- Nếu request đã `executed|failed`, execute API trả lại cached result.
- Execute stream hỗ trợ replay cached result (`stage/resume`, `answer_chunk`, `result`).

## 4) SQL Safety & Data Privacy

### 4.1 SQL Guard Pipeline
1. Parse toàn bộ SQL bằng `sqlglot.parse`; filter `None` statements để tránh false-positive multi-statement block.
2. Reject nếu không phải single statement.
3. Reject DDL/DML/control statements qua AST + keyword blocklist.
   - Token có trailing space (`DROP `, `DELETE `, ...) dùng substring match.
   - Token không rõ ranh giới (`BEGIN`, `COMMIT`, `ROLLBACK`) dùng `re.search(r'\bTOKEN\b')` — tránh block cột hợp lệ như `begin_time`, `commit_date`.
4. Chỉ sau đó mới chạy `EXPLAIN` (SQL đã rstrip trailing semicolon trước EXPLAIN).

### 4.2 Ask Anti-Profiling
- Ask path chặn pattern profiling như `APPROX_DISTINCT`, `HISTOGRAM`, `TABLESAMPLE`, `WIDTH_BUCKET`, `APPROX_PERCENTILE`.
- `SELECT DISTINCT` và `COUNT(DISTINCT ...)` là SQL hợp lệ, **không bị chặn**.

### 4.3 Metadata Visibility
- Cột có `visibility=excluded` bị loại khỏi schema context/tool output cho agent.

### 4.4 Judge Input Masking
- Sample rows trước Judge được mask heuristic với cột nhạy cảm:
  - `email`, `phone`, `password`, `hash`, `card`, `token`, `secret`, `ssn`

### 4.5 Semantic Metric Priority
- SQL generator prompt luôn nhận `metric_context` đã format theo metric formula/dimensions/caveats.
- Rule cứng trong prompt: nếu metric hint phù hợp đã tồn tại thì không tự bịa công thức mới.

### 4.6 Column Hints Pipeline
- `gravitino_metadata.yaml` chứa enum values và description cho từng cột (ví dụ: `status: [paid, pending, cancelled, refunded, failed]`).
- `generator_node` đọc `load_metadata_hints()` → lọc hints theo candidate tables (fuzzy match theo bare table name) → truyền vào `generate_sql_prompt` qua param `hints_context`.
- Prompt quy tắc cứng: "PHẢI dùng đúng giá trị enum trong WHERE clause" — tránh `status = 'completed'` sai khi không có dữ liệu.
- Admin quản lý hints qua Semantic Editor; save → reload như metrics.

## 5) Model Lifecycle & VRAM Discipline
- Node role tách biệt:
  - orchestrator
  - generator
  - judge
- Ollama được unload **một lần duy nhất** sau toàn bộ tool-calling loop (không phải sau mỗi iteration), sử dụng `resolved_model` đúng cho cả unified/advanced mode.
- Orchestrator tool-calling loop giới hạn **4 iterations**, context budget **24k chars**, tool call **dedup**, tool result cap **2000 chars**.
- Logging lifecycle có `infer_start`, `infer_end`, `unload` theo node/model.

## 6) Admin Control Surface

### 6.1 Health Dashboard
- Probe thật các service:
  - Trino (`SELECT 1`)
  - Ollama (`/api/tags`)
  - Gravitino MCP (`list_tools`)
  - SQLite (`SELECT 1`)
- Có nút refresh health ở UI admin.

### 6.2 Settings Coverage
- Admin save bảo vệ API key: giá trị masked (`•`) gửi lại sẽ bị bỏ qua, không ghi đè key thật.
- Global credentials:
  - `openai_api_key`
  - `anthropic_api_key`
  - `gemini_api_key`
  - `groq_api_key`
  - `ollama_url`
- Node routing độc lập (mix-and-match):
  - `orchestrator_provider`, `orchestrator_model`
  - `generator_provider`, `generator_model`
  - `judge_provider`, `judge_model`
- Trino connectivity:
  - `trino_host`, `trino_port`, `trino_catalog`, `trino_schema`, `trino_user`, `trino_http_scheme`
- Gravitino/observability links:
  - `gravitino_url`, `gravitino_mcp_url`, `gravitino_ui_url`, `phoenix_ui_url`, `trino_ui_url`
- Runtime knobs:
  - `query_timeout`, `query_retry`, `max_rows`, `pending_ttl_seconds`, `llm_timeout_seconds`, `language`

### 6.3 Semantic GitOps
- Admin có thể load/save/reload `business_metrics.yaml` qua semantic endpoints.
- Sau `Save`, UI gọi thêm `semantic/reload` rồi load lại admin data để editor phản ánh đúng bản YAML mới nhất.
- `semantic/reload` cũng clear metadata schema cache (`_SCHEMA_CACHE.clear()` + `_TABLE_INDEX_CACHE = None`) để đảm bảo schema mới nhất được dùng sau khi MCP recover.

## 7) Frontend Behavior

### 7.1 Login
- Form `username/password`.
- Redirect theo role sau login:
  - `USER` -> `/chat`
  - `ADMIN` -> `/admin`

### 7.2 User Workspace (`/chat`)
- Sidebar: `New Chat` + history theo user.
- Main canvas: markdown text, SQL card (copy), approval actions, table, export CSV, clarification/stream states.
- Nếu query đụng dữ liệu nhạy cảm, chat card hiển thị policy warning + nhãn elevated approval.
- `currentThreadId` lưu local state và reset khi `New Chat`.

### 7.3 Admin Portal (`/admin`)
- 5 tabs:
  1. `Datasource Inventory`
  2. `System Health & Dashboard`
  3. `LLM Routing & Settings`
  4. `Semantic GitOps Editor`
  5. `Observability & External Hub`
- Visual language nâng cấp theo hướng `Ultra-clean B2B` (Inter + JetBrains Mono, light/dark mode, card surfaces).
- Tab `LLM Routing & Settings` dùng cấu trúc card:
  1. `Global API Keys`
  2. `Orchestrator Settings`
  3. `Generator Settings`
  4. `Judge Settings`

## 8) Transport & Proxy
- Streaming endpoints dùng HTTP POST.
- Frontend đọc stream qua `ReadableStream`.
- `ui/nginx.conf` cho `/api/`:
  - `proxy_read_timeout 120s`
  - `proxy_buffering off`
  - `proxy_cache off`

## 9) Gravitino MCP Infrastructure
- Deploy MCP chính chủ qua service `gravitino-mcp` trong `docker-compose.yml`.
- `kur-api` dùng endpoint nội bộ: `http://gravitino-mcp:8000/mcp`.
- Public port mapping: `8001 -> 8000` cho mục đích debug/ops bên ngoài container network.

## 10) Known Boundaries (Intentional)
- Nếu model Ollama chưa được pull sẵn, node dùng provider `ollama` sẽ fail khi invoke.
- MCP health phụ thuộc endpoint `gravitino_mcp_url`; nếu URL sai thì metadata tools sẽ degraded.

## 11) Hardening Pass Round 2 (2026-04-28)

| # | Bug | File(s) | Fix |
|---|-----|---------|-----|
| 1 | Masked API key ghi đè key thật | `api.py` | Detect `•` trong API key fields → skip update |
| 2 | Stream double-persist | `api.py` | Guard: chỉ persist 1 assistant message |
| 3 | SELECT DISTINCT bị block sai | `graph.py` | Bỏ khỏi blocklist |
| 4 | Thread ownership bypass | `thread_service.py`, `api.py` | `save_message` check user_id ownership |
| 5 | Ollama unload loop + wrong model | `graph.py`, `llm_runtime.py` | Unload 1 lần trong `finally`, dùng `resolved_model` |
| 6 | Clarification trigger metric search | `graph.py` | Bỏ `clarification` khỏi `_is_data_intent` |
| 7 | MCP tạo thread mới mỗi call | `gravitino_mcp_client.py` | Shared `ThreadPoolExecutor` (4 workers) |
| 8 | Execute result mất khi crash | `graph.py` | Save result ngay sau execute, trước judge |
| 9 | Metadata cache stale | `metadata_service.py`, `api.py` | `cache_clear()` khi admin reload |
| 10 | Settings đọc disk mỗi lần | `config.py` | In-memory cache 5s TTL |
| 11 | Groq context tràn | `graph.py` | 4 iterations, 24k budget, dedup, result cap |
| 12 | Gravitino catalog recreate | `bootstrap_gravitino.py` | Return sớm nếu catalog đã tồn tại |
| 13 | Default model không tương thích Groq | `settings.json` | Đổi sang `llama-3.3-70b-versatile` |
| 14 | Groq tool-call failed_generation | `graph.py` | `_extract_failed_generation_json` parse error JSON trước fallback |
| 15 | qualify_sql trailing semicolon | `trino_service.py` | rstrip trước EXPLAIN + AST round-trip cho changed=True |
| 16 | Fragile SQL extraction | `graph.py` | `_extract_sql_from_response` regex (fenced code block) |
| 17 | _table_index stale vô hạn | `metadata_service.py` | TTL 120s + `_get_client()` factory thay singleton |
| 18 | Trino error bị cắt | `graph.py` | Preserve full error từ `execute_query_node` |
| 19 | sqlglot None statements | `trino_service.py` | Filter `None` trước khi count statements |
| 20 | char budget check tại iteration 0 | `graph.py` | Skip check khi `iteration == 0` |
| 21 | Error message lộ internal | `graph.py` | User-friendly Vietnamese messages trong `generator_node` |

## 12) Hardening Pass Round 3 (2026-05-04)

| # | Bug | File(s) | Fix |
|---|-----|---------|-----|
| A | BEGIN/COMMIT/ROLLBACK false-positive block | `trino_service.py` | Word-boundary regex `\bTOKEN\b` cho 3 token không có space |
| B | Column hints dead code | `semantic_service.py`, `graph.py`, `llm_runtime.py` | `_render_hints_context` + `hints_context` param trong `generate_sql_prompt` |
| C | `_cached_table_schema` lru_cache không TTL | `metadata_service.py` | Đổi sang TTL dict cache 120s; không cache khi `columns=[]` |
| D | `chat_ask` mất user message khi fail | `api.py` | Save user turn trước invoke; save error message trong except |
| E | qualify_sql AST round-trip regression | `trino_service.py` | `changed=False` chỉ `rstrip('; \n\t')`, không render AST |
| F | `import re` inline trong functions | `graph.py` | Move to module-level import |
| G | `_extract_failed_generation_json` regex fragile | `graph.py` | Thử cả single/double-quote pattern; escape đúng |
| H | Streaming error event sau done event | `api.py` | `success_event_emitted` flag; chỉ emit trailing error nếu chưa có success event |

## 13) Hardening Pass Round 4 (2026-05-06) — Conversation Memory

| # | Bug | File(s) | Fix |
|---|-----|---------|-----|
| I | Double-memory duplication | `api.py` | Chỉ gửi current user message vào graph; LangGraph checkpoint (`operator.add`) tự accumulate — SQLite thread_service chỉ dùng cho UI display |
| J | `meta_chat` không đọc history | `agent/graph.py` | Thêm `meta_chat_node`: free-form LLM call (không JSON constraint) nhận full accumulated state messages, trả lời dựa trên lịch sử thật |
| K | Orchestrator route meta_chat sai | `agent/graph.py` | Pre-check `_looks_like_meta_chat(question)` ở đầu `orchestrator_node` trước LLM call; mở rộng hint patterns; `route_after_orchestrator` thêm nhánh `meta_chat_node` |
| L | `get_simple_llm` thiếu | `app/services/llm_runtime.py` | Thêm `get_simple_llm(node_role)` — reuse `_build_chat_model`, không bind tools, dùng cho free-form nodes |
