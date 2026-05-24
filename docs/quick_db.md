   Tổng quan Kurd_v2 — Kur Platform
## 🎯 Bản chất
Kur là nền tảng Text-to-SQL dạng Trino-only, approval-first, local-first — người dùng hỏi bằng ngôn ngữ tự nhiên → hệ thống sinh SQL → user duyệt → execute → trả kết quả + tóm tắt.

## 🏗️ Kiến trúc (đã đọc kỹ từ docs + code)

| Layer | Mô tả | Files chính |
| --- | --- | --- |
| UI | Vanilla JS SPA, route guard RBAC, stream qua fetch+ReadableStream | ui/app.js (50K), ui/style.css |
| API | FastAPI, CORS, auth/RBAC, stream SSE, persist state | app/api.py (820 dòng) |
| Agent | LangGraph Ask/Execute graphs, 4 nodes: Orchestrator→Generator + MetaChat, Execute→Judge | agent/graph.py (1133 dòng) |
| Services | LLM runtime (5 providers), metadata (Gravitino MCP + Trino fallback), semantic YAML, Trino SQL guard | app/services/*.py |
Infra | Docker Compose: kur-api, kur-ui, trino, postgres, gravitino, gravitino-mcp, phoenix, ollama | docker-compose.yml |

## 📐 2 Diagram kiến trúc (PNG)
- Kur_platform_architeture.png — Sơ đồ tổng quan 5 layers: Browser → API → Agent → Metadata/LLM → Connection (Trino/PostgreSQL)
- AI_layer.png — Chi tiết AI flow: Orchestrator → Meta-Chat / Generator → Pending Request → Execute → Judge → Final Response

## 📋 4 File MD quan trọng
- Architecture.md (525 dòng) — Architecture Report hoàn chỉnh: topology, API surface, control flow, LLM routing, state model, metadata stack, prompts catalog, algorithms/scoring, 20 critical gaps, remediation roadmap
- latest_blueprint.md (284 dòng) — Blueprint thực thi: runtime arch, API contract, ask/execute flow, SQL safety, model lifecycle, admin control, transport, hardening log (Round 2-4, ~25 bugs)
- Kur_5_7min_Presentation_Script.md (507 dòng) — Script thuyết trình 10-13 phút với full abstract, opening hook, 4 failure points, competitive landscape, architecture deep-dive, demo protocol, honest assessment, roadmap
- frontend_blueprint.md (72 dòng) — Blueprint frontend: routes, transport rules, user workspace UX, admin portal tabs, semantic GitOps UX contract

## 🔑 Key Design Decisions
- Approval-first: Ask chỉ sinh SQL, không execute → User review + approve → Execute mới chạy
- 4-node LangGraph: Orchestrator (intent+tools) → Generator (SQL) / MetaChat (free-form) → Judge (summary)
- Semantic grounding: business_metrics.yaml + fuzzy scoring → metric formula bắt buộc trong SQL prompt
- Trino fallback: Khi Gravitino MCP down → tự động query information_schema
- 5-round hardening: 25+ bugs fixed (crash safety, context overflow, memory duplication, keyword false-positive, etc.)