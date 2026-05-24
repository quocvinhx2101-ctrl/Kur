# Kur Platform

Kur là nền tảng cho bài toán text-to-SQL

## 1) Kiến trúc tổng quan

![AI layer](/docs/AI_layer.png)

![Platform](/docs/Kur_platform_architeture.png)


## 2) Thành phần chính

- Frontend: `ui/app.js`
- Backend API: `app/api.py`
- Graph orchestration: `agent/graph.py`
- SQL execution guard: `app/services/trino_service.py`
- Metadata adapter: `app/services/metadata_service.py`, `app/services/gravitino_mcp_client.py`
- Auth/RBAC: `app/services/auth_service.py`
- State stores: `app/services/sqlite_store.py`, `app/services/thread_service.py`, `app/services/pending_query_store.py`
- LLM runtime: `app/services/llm_runtime.py`

## 3) Chạy bằng Docker Compose

### Prerequisites
- Docker Engine + Docker Compose plugin

### 1. Chuẩn bị env
- Copy `.env.example` thành `.env` và chỉnh nếu cần.
- Mặc định local:
  - Admin: `admin / admin123`
  - User: `user / user123`

### 2. Build & run
```bash
docker compose up -d --build
```

### 3. Truy cập
- UI: `http://localhost:8501`
- API: `http://localhost:8000`
- Gravitino UI: `http://localhost:8090`
- Trino UI: `http://localhost:8082`
- Phoenix: `http://localhost:6006`

### 4. Theo dõi logs
```bash
docker compose logs -f kur-api
```

### 5. Dừng / xóa stack local
```bash
# stop
docker compose stop

# stop + remove containers/network
docker compose down

# remove luôn volumes (cẩn thận mất data SQLite/Ollama)
docker compose down -v
```

## 4) Cài trên máy khác (server/VPS/máy mới)

### 4.1 Yêu cầu tối thiểu
- OS Linux x86_64 (Ubuntu 22.04+ khuyến nghị)
- Docker Engine + Docker Compose plugin
- RAM >= 16GB (khuyến nghị 32GB nếu dùng local LLM nặng)
- Disk >= 50GB (Ollama model + logs + data)
- Mở cổng theo nhu cầu:
  - `8501` (UI)
  - `8000` (API)
  - `8082` (Trino UI, optional)
  - `8090` (Gravitino UI, optional)
  - `6006` (Phoenix, optional)

### 4.2 Đồng bộ source code
```bash
git clone <your-repo-url> kur
cd kur
```

Nếu bạn copy source thủ công (scp/rsync), đảm bảo đủ các file:
- `docker-compose.yml`
- `.env.example`
- `trino/catalog/memory.properties`
- `trino/catalog/postgresql.properties`
- `postgres/init/01_retail_schema_seed.sql`
- `ui/nginx.conf`

### 4.3 Chuẩn bị cấu hình `.env`
```bash
cp .env.example .env
```

Tối thiểu cần chỉnh:
- `AUTH_SECRET` (bắt buộc đổi trên môi trường ngoài local)
- `ADMIN_PASSWORD`, `USER_PASSWORD`
- `TRINO_*`, `GRAVITINO_*` nếu hostname/port khác mặc định
- `PHOENIX_*`, `TRINO_UI_URL` theo domain thật

Nếu dùng model routing mới:
- `LLM_MODE=unified|advanced`
- Unified mode:
  - `UNIFIED_PROVIDER=ollama|openai|anthropic|gemini|groq`
  - `UNIFIED_MODEL=...`
- Advanced mode:
  - `ORCHESTRATOR_PROVIDER`, `GENERATOR_PROVIDER`, `JUDGE_PROVIDER`
  - `ORCHESTRATOR_MODEL`, `GENERATOR_MODEL`, `JUDGE_MODEL`
- Global credentials:
  - `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `GROQ_API_KEY`

### 4.4 Build và khởi động lần đầu
```bash
docker compose up -d --build
```

Kiểm tra service:
```bash
docker compose ps
docker compose logs -f kur-api
```

### 4.5 Verify nhanh sau khi lên máy mới
```bash
# API health basic
curl -sS http://localhost:8000/openapi.json >/dev/null && echo "API OK"

# UI
curl -I http://localhost:8501
```

Đăng nhập:
- UI: `http://<server-ip-or-domain>:8501`
- Admin mặc định từ `.env` (nên đổi ngay sau lần đầu)

### 4.6 Backup/restore dữ liệu state
State chính nằm ở volume `kur_data` (`/app/data/kur_state.db`).

Backup nhanh:
```bash
docker run --rm -v kur_kur_data:/data -v $PWD:/backup alpine \
  sh -c 'cp -r /data /backup/kur_data_backup'
```

Restore cần dừng stack trước:
```bash
docker compose down
# copy ngược dữ liệu backup vào volume (tuỳ chiến lược vận hành của bạn)
docker compose up -d
```

## 5) Cấu hình quan trọng (`.env`)

### Auth
- `AUTH_SECRET`
- `ADMIN_USERNAME`, `ADMIN_PASSWORD`
- `USER_USERNAME`, `USER_PASSWORD`

### Trino
- `TRINO_HOST`, `TRINO_PORT`, `TRINO_CATALOG`, `TRINO_SCHEMA`, `TRINO_USER`, `TRINO_HTTP_SCHEME`
- `QUERY_TIMEOUT` (sync execute timeout)
- `QUERY_RETRY` (retry execution attempts)
- `MAX_ROWS`

### PostgreSQL seed datasource
- Service `postgres` được seed tự động từ `postgres/init/01_retail_schema_seed.sql`
- Trino đọc datasource này qua `trino/catalog/postgresql.properties`

### Gravitino
- `GRAVITINO_URL`
- `GRAVITINO_MCP_URL`
- `GRAVITINO_UI_URL`

### Ollama
- `OLLAMA_BASE_URL`
- `LLM_TIMEOUT_SECONDS`

### LLM routing + providers
- `LLM_MODE` (`unified|advanced`)
- Unified: `UNIFIED_PROVIDER`, `UNIFIED_MODEL`
- Advanced: `ORCHESTRATOR_PROVIDER`, `GENERATOR_PROVIDER`, `JUDGE_PROVIDER`
- Node models: `ORCHESTRATOR_MODEL`, `GENERATOR_MODEL`, `JUDGE_MODEL`
- Keys/base URLs:
  - `OPENAI_API_KEY`, `OPENAI_BASE_URL`
  - `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`
  - `GOOGLE_API_KEY`, `GROQ_API_KEY`

### State/Observability
- `PENDING_TTL_SECONDS`
- `PHOENIX_COLLECTOR_ENDPOINT`
- `PHOENIX_UI_URL`
- `TRINO_UI_URL`

