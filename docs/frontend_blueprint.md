# Kur Frontend Blueprint (RBAC Split)

Updated: 2026-04-28

## 1) Frontend Structure
- Vanilla JS SPA, no build step.
- Routes:
  - `/login`
  - `/chat/*`
  - `/admin/*`
- Route guards:
  - chưa auth -> `/login`
  - `USER` vào `/admin` -> redirect `/chat`

## 2) Transport Rules
- Ask/execute streaming dùng `fetch + ReadableStream`.
- Không dùng `EventSource`.
- Request body là `POST` JSON, hỗ trợ prompt dài.
- Stream events chính:
  - ask: `stage`, `llm`, `tool_call`, `prepared`, `clarification`, `done`, `error`
  - execute: `stage`, `answer_chunk`, `result`, `error`
- NGINX proxy cho `/api/` phải:
  - `proxy_read_timeout 120s`
  - `proxy_buffering off`
  - `proxy_cache off`

## 3) User Workspace
- Sidebar trái:
  - `New Chat`
  - history theo `user_id`
- Main area:
  - markdown answer
  - SQL card có copy
  - approval actions (`Approve`, `Skip`)
  - data table + export CSV
  - clarification message
  - policy warning banner cho sensitive query
  - nhãn `Approve (Elevated)` khi backend trả `requires_elevated_approval=true`
- State bắt buộc ở frontend:
  - `token`
  - `user`
  - `currentThreadId`

## 4) Admin Portal
- Tabs:
  - `Datasource Inventory`
  - `System Health & Dashboard`
  - `LLM Routing & Settings`
  - `Semantic GitOps Editor`
  - `Observability & External Hub`
- Admin mới nhìn thấy:
  - datasource overview
  - health probes
  - model routing + provider keys
  - semantic YAML editor
  - external infra links

## 5) Semantic GitOps UX Contract
- `Save` phải gọi:
  1. `POST /api/admin/semantic/save`
  2. `POST /api/admin/semantic/reload`
  3. `loadAdminData()`
  4. `renderAdmin()`
- `Reload Metadata` phải gọi `semantic/reload` rồi load lại data.
- Textarea editor luôn phản ánh bản semantic YAML mới nhất trên server sau save/reload.

## 6) UX Non-Negotiables
- Chat area giữ visual language hiện tại.
- User không thấy bất kỳ control hạ tầng nào.
- Admin portal ưu tiên tính vận hành, không ưu tiên trang trí.
- `New Chat` phải reset `currentThreadId`.
