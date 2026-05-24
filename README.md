# Kur Platform

Kur is a platform for solving the text-to-SQL problem.

## 1) Overall Architecture

![AI layer](/docs/AI_layer.png)

![Platform](/docs/Kur_platform_architeture.png)

## 2) Core Components

* Frontend: `ui/app.js`
* Backend API: `app/api.py`
* Graph orchestration: `agent/graph.py`
* SQL execution guard: `app/services/trino_service.py`
* Metadata adapter: `app/services/metadata_service.py`, `app/services/gravitino_mcp_client.py`
* Auth/RBAC: `app/services/auth_service.py`
* State stores: `app/services/sqlite_store.py`, `app/services/thread_service.py`, `app/services/pending_query_store.py`
* LLM runtime: `app/services/llm_runtime.py`

## 3) Run with Docker Compose

### Prerequisites

* Docker Engine + Docker Compose plugin

### 1. Prepare environment variables

* Copy `.env.example` to `.env`
* Default local credentials:

  * Admin: `admin / admin123`
  * User: `user / user123`

### 2. Build & run

```bash
docker compose up -d --build
```

### 3. Access services

* UI: `http://localhost:8501`
* API: `http://localhost:8000`
* Gravitino UI: `http://localhost:8090`
* Trino UI: `http://localhost:8082`
* Phoenix: `http://localhost:6006`

### 4. View logs

```bash
docker compose logs -f kur-api
```

### 5. Stop / remove local stack

```bash
# stop
docker compose stop
docker compose down
docker compose down -v
```

## 4) Deploy on Another Machine (Server/VPS/New Machine)

### 4.1 Minimum Requirements

* Linux x86_64 OS (Ubuntu 22.04+ recommended)
* Docker Engine + Docker Compose plugin
* RAM >= 16GB (32GB recommended for heavy local LLMs)
* Disk >= 50GB (Ollama models + logs + data)
* Open ports as needed:

  * `8501` (UI)
  * `8000` (API)
  * `8082` (Trino UI, optional)
  * `8090` (Gravitino UI, optional)
  * `6006` (Phoenix, optional)

### 4.2 Sync source code

```bash
git clone <your-repo-url> kur
cd kur
```

If you copy the source manually (`scp/rsync`), make sure these files exist:

* `docker-compose.yml`
* `.env.example`
* `trino/catalog/memory.properties`
* `trino/catalog/postgresql.properties`
* `postgres/init/01_retail_schema_seed.sql`
* `ui/nginx.conf`

### 4.3 Prepare `.env` configuration

```bash
cp .env.example .env
```

At minimum, update:

* `AUTH_SECRET`
* `ADMIN_PASSWORD`, `USER_PASSWORD`
* `TRINO_*`, `GRAVITINO_*` if hostname/port differs from default
* `PHOENIX_*`, `TRINO_UI_URL` for the actual domain

If using the new model routing:

* `LLM_MODE=unified|advanced`
* Unified mode:

  * `UNIFIED_PROVIDER=ollama|openai|anthropic|gemini|groq`
  * `UNIFIED_MODEL=...`
* Advanced mode:

  * `ORCHESTRATOR_PROVIDER`, `GENERATOR_PROVIDER`, `JUDGE_PROVIDER`
  * `ORCHESTRATOR_MODEL`, `GENERATOR_MODEL`, `JUDGE_MODEL`
* Global credentials:

  * `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `GROQ_API_KEY`

### 4.4 Build and start for the first time

```bash
docker compose up -d --build
```

Check services:

```bash
docker compose ps
docker compose logs -f kur-api
```

### 4.5 Quick verification after deployment

```bash
# API health basic
curl -sS http://localhost:8000/openapi.json >/dev/null && echo "API OK"

# UI
curl -I http://localhost:8501
```

Login:

* UI: `http://<server-ip-or-domain>:8501`
* Default admin credentials from `.env`

### 4.6 Backup/restore state data

Primary state is stored in the `kur_data` volume (`/app/data/kur_state.db`).

Quick backup:

```bash
docker run --rm -v kur_kur_data:/data -v $PWD:/backup alpine \
  sh -c 'cp -r /data /backup/kur_data_backup'
```

To restore, stop the stack first:

```bash
docker compose down
# copy backup data back into the volume (depending on your operational strategy)
docker compose up -d
```

## 5) Important Configuration (`.env`)

### Auth

* `AUTH_SECRET`
* `ADMIN_USERNAME`, `ADMIN_PASSWORD`
* `USER_USERNAME`, `USER_PASSWORD`

### Trino

* `TRINO_HOST`, `TRINO_PORT`, `TRINO_CATALOG`, `TRINO_SCHEMA`, `TRINO_USER`, `TRINO_HTTP_SCHEME`
* `QUERY_TIMEOUT` (sync execute timeout)
* `QUERY_RETRY` (retry execution attempts)
* `MAX_ROWS`

### PostgreSQL seed datasource

* Service `postgres` is automatically seeded from `postgres/init/01_retail_schema_seed.sql`
* Trino reads this datasource through `trino/catalog/postgresql.properties`

### Gravitino

* `GRAVITINO_URL`
* `GRAVITINO_MCP_URL`
* `GRAVITINO_UI_URL`

### Ollama

* `OLLAMA_BASE_URL`
* `LLM_TIMEOUT_SECONDS`

### LLM routing + providers

* `LLM_MODE` (`unified|advanced`)
* Unified: `UNIFIED_PROVIDER`, `UNIFIED_MODEL`
* Advanced: `ORCHESTRATOR_PROVIDER`, `GENERATOR_PROVIDER`, `JUDGE_PROVIDER`
* Node models: `ORCHESTRATOR_MODEL`, `GENERATOR_MODEL`, `JUDGE_MODEL`
* Keys/base URLs:

  * `OPENAI_API_KEY`, `OPENAI_BASE_URL`
  * `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`
  * `GOOGLE_API_KEY`, `GROQ_API_KEY`

### State/Observability

* `PENDING_TTL_SECONDS`
* `PHOENIX_COLLECTOR_ENDPOINT`
* `PHOENIX_UI_URL`
* `TRINO_UI_URL`
