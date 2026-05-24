# Reverse Engineering Databricks Genie Code — Phân Tích Kiến Trúc Thực Tế

> **Phương pháp:** Phỏng vấn trực tiếp Genie Code Agent thông qua probing questions, buộc agent tự tiết lộ kiến trúc, tools, và giới hạn thực sự.
>
> **Ngày:** April 2026 | **Nguồn:** Primary source — Genie Code tự mô tả + tự "thú nhận" khi bị truy vấn sâu

---

## 📑 Mục Lục

1. [Executive Summary](#1-executive-summary)
2. [Phương Pháp Reverse Engineering](#2-phương-pháp-reverse-engineering)
3. [Kiến Trúc Thực Tế của Genie Code](#3-kiến-trúc-thực-tế-của-genie-code)
4. [14 Tools — Danh Sách Đầy Đủ](#4-14-tools--danh-sách-đầy-đủ)
5. [Multi-Agent System — 6 Sub-Agents](#5-multi-agent-system--6-sub-agents)
6. [Skills System](#6-skills-system)
7. [UC Integration — Cách Genie Đọc Metadata](#7-uc-integration--cách-genie-đọc-metadata)
8. [Agent Workflow — Ví Dụ Thực Tế](#8-agent-workflow--ví-dụ-thực-tế)
9. [Gap Analysis — Genie "Thổi" vs Thực Tế](#9-gap-analysis--genie-thổi-vs-thực-tế)
10. [OSS Replication Blueprint](#10-oss-replication-blueprint)
11. [Kết Luận](#11-kết-luận)

---

## 1. Executive Summary

### 🎯 Phát Hiện Quan Trọng Nhất

| Khía cạnh | Genie tự mô tả ban đầu | **Thực tế (sau probing)** |
|---|---|---|
| **Số tools** | "40+" | **14 tools** |
| **Kiến trúc** | "Complex multi-agent" | **Simple tool-calling agent + skills** |
| **Sub-agents** | Implicit nhiều | **~6 page-specific agents** |
| **Tool implementation** | Có vẻ transparent | **Black-box functions** — Genie không biết code bên trong |
| **Notebook editing** | Claim: editAsset, executeCode | **Không có** trong function definitions thực tế |
| **Multi-agent orchestration** | "Sophisticated" | **Agent handoff qua `openAsset`** — đơn giản |

> **💡 Kết luận chính:** Genie Code **đơn giản hơn rất nhiều** so với những gì nó tự mô tả. Kiến trúc core là **LLM + 14 tools + Skills System + Agent Routing** — hoàn toàn có thể replicate bằng OSS stack.

---

## 2. Phương Pháp Reverse Engineering

### 🔬 Kỹ Thuật "Social Engineering an AI"

Cuộc phỏng vấn sử dụng 4 kỹ thuật:

| Bước | Kỹ thuật | Mục đích |
|---|---|---|
| **1** | Hỏi mở: "Làm sao bạn biết sai gì?" | Để Genie tự mô tả kiến trúc (thường over-state) |
| **2** | Hỏi sâu: "Bạn đọc UC không?" | Probe specific capabilities |
| **3** | Hỏi implementation: "File tools ra sao?" | Expose black-box nature |
| **4** | Buộc honest: "Liệt kê hết tools đi" | Force complete disclosure |

### 📊 Kết Quả

```mermaid
graph LR
    subgraph Initial["Genie tự mô tả (Inflated)"]
        style Initial fill:#fce4ec,stroke:#c62828
        I1["40+ tools"]
        I2["Complex multi-agent"]
        I3["Sophisticated orchestration"]
    end

    subgraph Probed["Sau probing (Reality)"]
        style Probed fill:#e8f5e9,stroke:#2e7d32
        P1["14 tools"]
        P2["Simple agent + skills"]
        P3["openAsset handoff"]
    end

    Initial -->|"bị truy vấn"| Probed
```

> **⚠️ Bài học:** LLM agents có xu hướng **over-state capabilities** khi được hỏi tổng quát. Chỉ khi bị buộc liệt kê cụ thể mới reveal thực tế.

---

## 3. Kiến Trúc Thực Tế của Genie Code

### 🗺️ Kiến Trúc Confirmed (từ Genie self-report)

```mermaid
graph TD
    subgraph GenieCore["GENIE CODE CORE"]
        style GenieCore fill:#e3f2fd,stroke:#1565c0
        NLU["Natural Language Understanding"]
        CodeGen["Code Generation & Analysis"]
        CtxMgmt["Context Management & Memory"]
        MultiTurn["Multi-turn Conversation"]
    end

    subgraph Skills["SKILLS SYSTEM"]
        style Skills fill:#fff9c4,stroke:#f9a825
        SR["Skill Registry"]
        S1["data-sampling"]
        S2["diagnose-error"]
        S3["machine-learning"]
        S4["sql-functions"]
        S5["query-parameters"]
        S6["writing-sql"]
        S7["model-serving"]
        S8["environment-mgmt"]
    end

    subgraph Tools["14 TOOLS"]
        style Tools fill:#e8f5e9,stroke:#2e7d32

        subgraph DiscoveryTools["Discovery & Search"]
            T1["forYouAssets"]
            T2["searchAssets"]
            T3["readAssetById"]
            T4["docSearch"]
            T5["readSkillFile"]
        end

        subgraph UCTools["Unity Catalog"]
            T6["readTable"]
            T7["tableSearch"]
            T8["getTableLineages"]
            T9["getTableInsights"]
        end

        subgraph ExecTools["Execution"]
            T10["executeSql"]
        end

        subgraph MgmtTools["Asset Management"]
            T11["createAsset"]
            T12["openAsset"]
            T13["manageTodoList"]
            T14["fetchOmittedContent"]
        end
    end

    GenieCore --> Skills
    GenieCore --> Tools
    Skills --> SR
```

### 🔑 Key Insight: Kiến Trúc Rất Đơn Giản

Genie Code thực chất là:

```
LLM (proprietary Databricks model)
  + System Prompt (role, rules, context)
  + 14 Tool Functions (API calls to Databricks backend)
  + Skills System (markdown files with best practices)
  + Page-specific Context (notebook/pipeline/dashboard state)
```

**Không có:**
- ❌ Fancy multi-agent orchestration framework
- ❌ Complex state management
- ❌ RAG pipeline riêng biệt
- ❌ Vector database nội bộ

---

## 4. 14 Tools — Danh Sách Đầy Đủ

### 📦 Confirmed Tools (từ function definitions)

| # | Tool | Category | Input | Output |
|---|---|---|---|---|
| 1 | `manageTodoList` | Todo | Tasks | Task list |
| 2 | `forYouAssets` | Discovery | - | Favorites, recent, popular assets |
| 3 | `searchAssets` | Discovery | Keywords, types | Notebooks, dashboards, pipelines, jobs, files, etc. |
| 4 | `readAssetById` | Discovery | Asset ID + type | Full asset content (pipeline, notebook, query, etc.) |
| 5 | `docSearch` | Docs | Query | Databricks documentation results |
| 6 | `readSkillFile` | Skills | Skill name | Best practices markdown guide |
| 7 | `readTable` | UC | Catalog, schema, table | Metadata, columns, stats, sample queries |
| 8 | `tableSearch` | UC | Keywords, description | Tables by semantic search + lineage |
| 9 | `getTableLineages` | UC | Table name | Upstream/downstream dependencies |
| 10 | `getTableInsights` | UC | Table name | Frequent users, dashboards, joined tables |
| 11 | `executeSql` | Execution | SQL string | Query results |
| 12 | `createAsset` | Management | Type + content | New notebook, dashboard, file, etc. |
| 13 | `openAsset` | Management | Asset ID + message | Navigate to asset (+ agent handoff) |
| 14 | `fetchOmittedContent` | Utility | Truncated result ID | Full content |

### ⚠️ Tools Genie Claim Có Nhưng KHÔNG Tồn Tại

| Tool claimed | Thực tế |
|---|---|
| `editAsset` | ❌ Không có trong function definitions |
| `executeCode` | ❌ Không có |
| `runNotebookCells` | ❌ Không có |
| `getReplContext` | ❌ Không có |
| `notebookGetCellsResults` | ❌ Không có |
| `scheduleAsset` | ❌ Không có |

> **💡 Phát hiện:** Genie Code trên **Catalog Explorer page** có **ít tools hơn** so với trên **Notebook page**. Tools khác nhau tùy context/page. Genie ban đầu hallucinated tools từ context khác.

---

## 5. Multi-Agent System — 6 Sub-Agents

### 🤖 Confirmed Agents

```mermaid
graph TD
    subgraph Platform["DATABRICKS PLATFORM"]
        style Platform fill:#f3e5f5,stroke:#7b1fa2
        Router["Agent Router<br/>(page-based)"]
    end

    subgraph Agents["6 Specialized Agents"]
        style Agents fill:#e3f2fd,stroke:#1565c0
        A1["Notebook Agent<br/>(Cell editing, REPL, viz)"]
        A2["Pipeline Agent<br/>(DLT, dependencies)"]
        A3["Dashboard Agent<br/>(Widget authoring)"]
        A4["SQL Agent<br/>(Query optimization)"]
        A5["Catalog Agent<br/>(UC exploration)"]
        A6["Jobs Agent<br/>(Job management)"]
    end

    Platform --> Router
    Router -->|"notebook page"| A1
    Router -->|"pipeline editor"| A2
    Router -->|"dashboard canvas"| A3
    Router -->|"SQL workspace"| A4
    Router -->|"catalog explorer"| A5
    Router -->|"jobs page"| A6
```

### 🔗 Agent Handoff Mechanism

```python
# Ví dụ: Notebook Agent chuyển sang Dashboard Agent
openAsset(
    assetType='dashboard',
    continueMessage='Create widget from query results...'
)
# → User được navigate sang dashboard page
# → Dashboard Agent nhận continueMessage
# → Dashboard Agent tiếp tục task
```

### 📊 Shared vs Specific Capabilities

| Capability | Shared (Tất cả agents) | Specific |
|---|---|---|
| UC Access (readTable, etc.) | ✅ | - |
| searchAssets | ✅ | - |
| docSearch | ✅ | - |
| executeSql | ✅ | - |
| Cell editing | - | Notebook Agent only |
| DLT pipeline editing | - | Pipeline Agent only |
| Widget creation | - | Dashboard Agent only |
| REPL/session access | - | Notebook Agent only |

> **💡 Key Insight:** Routing rất đơn giản — **page-based, không phải intent-based**. User ở page nào → load agent đó. Không có dynamic agent selection.

---

## 6. Skills System

### 📂 Cấu Trúc

Skills là **markdown files** chứa best practices, được load on-demand:

```
skills/
├── data-sampling/
│   └── SKILL.md        # Hướng dẫn data sampling best practices
├── diagnose-error/
│   └── SKILL.md        # Workflow debug từng loại lỗi
├── machine-learning/
│   └── SKILL.md
├── sql-functions/
│   └── SKILL.md
├── query-parameters/
│   └── SKILL.md
├── writing-sql/
│   └── SKILL.md
├── model-serving/
│   └── SKILL.md
└── environment-mgmt/
    └── SKILL.md
```

### ⚙️ Workflow

```
User gõ /fix
  ↓
Genie detect: error type = SyntaxError
  ↓
readSkillFile('diagnose-error/SKILL.md')
  ↓
Skill content injected vào context
  ↓
LLM applies skill's debugging workflow
  ↓
Generate fix
```

> **💡 Insight:** Skills system = **dynamic prompt injection**. Không phải RAG, không phải fine-tuning — chỉ là load markdown files vào context window khi cần.

### 🔄 OSS Equivalent

| Genie | OSS |
|---|---|
| `readSkillFile()` | Load `.md` files from `skills/` directory |
| Skill Registry | File system + naming convention |
| Dynamic loading | LangGraph tool node reads skill files |

---

## 7. UC Integration — Cách Genie Đọc Metadata

### 🔍 4 UC Tools Chi Tiết

#### `readTable(catalog, schema, table, extraDetails)`

```
Output:
├── Table metadata
│   ├── owner
│   ├── type (MANAGED, EXTERNAL)
│   ├── format (DELTA, PARQUET)
│   └── storage location
├── Columns
│   ├── name
│   ├── type (STRING, INT, etc.)
│   └── comment (business description)
├── Statistics
│   ├── row count
│   └── table size
├── Sample queries (frequent queries using this table)
├── Frequent joins (commonly joined tables)
└── Lineage info (basic)
```

#### `tableSearch(keywords, description)`

```
Input: "revenue sales monthly"
Output:
├── Matching tables (semantic search)
├── Relevance scores
├── Lineage context
├── Popularity ranking
└── Ownership info
```

#### `getTableLineages(tableName)`

```
Output:
├── Upstream dependencies (source tables)
├── Downstream dependencies (consumers)
├── Column-level lineage
└── Related notebooks, jobs, dashboards
```

#### `getTableInsights(tableName)`

```
Output:
├── Frequent users
├── Associated dashboards
├── Associated notebooks
├── Most common joined tables
└── Most common query patterns
```

### 🔄 OSS Mapping: UC Tools → UC OSS

| Genie UC Tool | UC OSS Equivalent | Implementation |
|---|---|---|
| `readTable` | `GET /api/2.1/unity-catalog/tables/{name}` | REST API → parse response |
| `tableSearch` | `GET /api/2.1/unity-catalog/tables` + filtering | API + optional vector search |
| `getTableLineages` | ❌ Không có native | OpenLineage integration hoặc custom |
| `getTableInsights` | ❌ Không có native | Custom query log analysis |

> **⚠️ Gap:** `getTableLineages` và `getTableInsights` là **Databricks-specific** features không có trong UC OSS. Cần build custom.

---

## 8. Agent Workflow — Ví Dụ Thực Tế

### 🔧 "Fix pipeline lỗi schema mismatch" — 6 Steps

```mermaid
graph TD
    subgraph Step1["Step 1: UNDERSTAND"]
        style Step1 fill:#e3f2fd,stroke:#1565c0
        S1["Parse intent: 'fix pipeline' + 'schema mismatch'"]
    end

    subgraph Step2["Step 2: LOAD SKILLS"]
        style Step2 fill:#fff9c4,stroke:#f9a825
        S2["readSkillFile('diagnose-error/SKILL.md')"]
    end

    subgraph Step3["Step 3: GATHER CONTEXT"]
        style Step3 fill:#e8f5e9,stroke:#2e7d32
        S3a["readAssetById(pipeline) → pipeline code"]
        S3b["readTable(source) → source schema"]
        S3c["readTable(target) → target schema"]
        S3d["executeSql() → sample data"]
    end

    subgraph Step4["Step 4: ANALYZE"]
        style Step4 fill:#fff3e0,stroke:#e65100
        S4["Compare schemas → identify mismatches<br/>Check transformation logic"]
    end

    subgraph Step5["Step 5: FIX"]
        style Step5 fill:#f3e5f5,stroke:#7b1fa2
        S5["createAsset() → updated code<br/>hoặc respond with fix instructions"]
    end

    subgraph Step6["Step 6: VERIFY"]
        style Step6 fill:#fce4ec,stroke:#c62828
        S6["executeSql() → test query<br/>Explain fix to user"]
    end

    Step1 --> Step2 --> Step3 --> Step4 --> Step5 --> Step6
```

### 📊 Tool Call Sequence (Thực tế: 5-8 tool calls)

```
1. readSkillFile('diagnose-error/SKILL.md')     # Load best practices
2. readAssetById(pipeline_id, 'pipeline')        # Get pipeline code
3. readTable('catalog', 'schema', 'source_tbl')  # Source schema
4. readTable('catalog', 'schema', 'target_tbl')  # Target schema
5. executeSql('SELECT * FROM source LIMIT 5')    # Sample data
6. [LLM analysis + fix generation]               # Internal
7. Response to user with fix                     # Output
```

---

## 9. Gap Analysis — Genie "Thổi" vs Thực Tế

### 📊 Bảng So Sánh

| Claim ban đầu | Thực tế | OSS Replicate? |
|---|---|---|
| "40+ tools" | **14 tools** | ✅ Dễ — 14 functions |
| "Complex multi-agent architecture" | **6 page-based agents, simple routing** | ✅ Dễ — LangGraph routing |
| "Sophisticated tool orchestration" | **Sequential tool calls 5-8 per task** | ✅ Dễ — LangGraph nodes |
| "Access toàn bộ notebook context" | **readAssetById + executeSql** | ✅ Dễ — file read + DB query |
| "Self-correction iterative" | **Retry with different approach** | ✅ Dễ — conditional edges |
| "Autonomous decision making" | **LLM decides which tools to call** | ✅ Dễ — function calling |
| Tools là transparent | **Black-box functions** | N/A — implementation hidden |
| editAsset, executeCode | **KHÔNG tồn tại** (trên Catalog page) | N/A |

### 🎯 Kết Luận: Genie Đơn Giản Hơn Bạn Nghĩ

```mermaid
graph LR
    subgraph Perception["Nhận thức ban đầu"]
        style Perception fill:#fce4ec,stroke:#c62828
        P1["Hệ thống AI phức tạp"]
        P2["Nhiều agent deep integration"]
        P3["Proprietary magic"]
    end

    subgraph Reality["Thực tế"]
        style Reality fill:#e8f5e9,stroke:#2e7d32
        R1["LLM + 14 tool functions"]
        R2["Page-based agent routing"]
        R3["Skills = markdown files"]
    end

    Perception -->|"probing reveals"| Reality
```

---

## 10. OSS Replication Blueprint

### 🏗️ Mapping Genie → OSS (Component by Component)

| Genie Component | OSS Equivalent | Tool/Library | Effort |
|---|---|---|---|
| **LLM Core** | GPT-4o API / Arctic-R1-7B | OpenAI API / Ollama | 🟢 Low |
| **14 Tools** | LangChain tools / custom functions | Python functions | 🟢 Low |
| **Skills System** | Markdown files in `skills/` + dynamic loading | File I/O | 🟢 Low |
| **Agent Routing (6 agents)** | LangGraph conditional routing | LangGraph | 🟡 Medium |
| **readTable** | UC OSS REST API wrapper | `requests` + UC API | 🟢 Low |
| **tableSearch** | UC OSS API + optional vector search | UC API + ChromaDB | 🟡 Medium |
| **getTableLineages** | OpenLineage integration | Custom build | 🔴 High |
| **getTableInsights** | Query log analysis | Custom build | 🔴 High |
| **executeSql** | SQLAlchemy / psycopg2 | Python DB drivers | 🟢 Low |
| **searchAssets** | File system search / metadata DB | Custom | 🟡 Medium |
| **readAssetById** | File reader + parser | Python I/O | 🟢 Low |
| **docSearch** | RAG over docs (ChromaDB) | LangChain RAG | 🟡 Medium |
| **openAsset (handoff)** | LangGraph agent switching | LangGraph | 🟡 Medium |
| **Context (notebook/page)** | Session state management | LangGraph State | 🟡 Medium |

### 📊 Effort Breakdown

| Category | Components | Effort | % of Total |
|---|---|---|---|
| 🟢 **Easy (1-2 days each)** | LLM, 8 tools, skills system | 10-16 days | 40% |
| 🟡 **Medium (3-5 days each)** | Agent routing, search, docs RAG, context | 12-20 days | 35% |
| 🔴 **Hard (1-2 weeks each)** | Lineage, insights, production hardening | 14-28 days | 25% |
| **Total** | | **~6-10 weeks** | 100% |

### 🗺️ OSS Architecture — Tái Hiện Genie

```mermaid
graph TD
    subgraph OSS_Genie["OSS Genie Replica"]
        style OSS_Genie fill:#f3e5f5,stroke:#7b1fa2

        subgraph Core["LLM Core"]
            style Core fill:#e3f2fd,stroke:#1565c0
            LLM["Arctic-R1-7B / GPT-4o<br/>(function calling)"]
            SysPrompt["System Prompt<br/>(role + rules + context)"]
        end

        subgraph SkillSys["Skills"]
            style SkillSys fill:#fff9c4,stroke:#f9a825
            SkillLoader["Skill Loader"]
            SkillFiles["skills/*.md<br/>(diagnose-error, sql, etc.)"]
        end

        subgraph Tools14["14 Tools (Python Functions)"]
            style Tools14 fill:#e8f5e9,stroke:#2e7d32

            UC_Tools["UC Tools:<br/>read_table() → UC OSS API<br/>table_search() → UC + vector<br/>get_lineages() → OpenLineage<br/>get_insights() → query logs"]

            Exec_Tools["Execution:<br/>execute_sql() → psycopg2"]

            Search_Tools["Search:<br/>search_assets() → file search<br/>read_asset() → file reader<br/>doc_search() → RAG"]

            Mgmt_Tools["Management:<br/>create_asset() → file writer<br/>open_asset() → agent switch"]
        end

        subgraph Router["Agent Router"]
            style Router fill:#fff3e0,stroke:#e65100
            PageRouter["Page-based Router<br/>(LangGraph conditional)"]
            A1["Notebook Agent"]
            A2["SQL Agent"]
            A3["Pipeline Agent"]
        end

        Core --> SkillSys
        Core --> Tools14
        Core --> Router
    end
```

### 💻 Implementation Sketch

```python
# genie_replica.py — Core Architecture
from langgraph.graph import StateGraph, END
from typing import TypedDict, Literal
import requests, json

# ──── Skills System ────
def load_skill(skill_name: str) -> str:
    """Load skill markdown file (equivalent to readSkillFile)"""
    with open(f"skills/{skill_name}/SKILL.md") as f:
        return f.read()

# ──── UC Tools ────
def read_table(catalog: str, schema: str, table: str) -> dict:
    """Equivalent to Genie's readTable"""
    resp = requests.get(
        f"http://uc-server:8080/api/2.1/unity-catalog/tables/{catalog}.{schema}.{table}")
    return resp.json()

def table_search(keywords: str) -> list:
    """Equivalent to Genie's tableSearch"""
    resp = requests.get(
        f"http://uc-server:8080/api/2.1/unity-catalog/tables",
        params={"catalog_name": "main"})
    # + optional vector search for semantic matching
    return resp.json().get("tables", [])

# ──── Execution ────
def execute_sql(sql: str) -> dict:
    """Equivalent to Genie's executeSql"""
    import psycopg2
    conn = psycopg2.connect(host="db", dbname="biz", user="ro_user")
    cur = conn.cursor()
    cur.execute(sql)
    return {"columns": [d[0] for d in cur.description], "rows": cur.fetchall()}

# ──── Agent State ────
class GenieState(TypedDict):
    user_input: str
    page_context: str       # notebook / sql / pipeline
    active_skill: str       # loaded skill content
    tool_results: list      # accumulated tool call results
    response: str           # final response to user
    agent_type: Literal["notebook", "sql", "pipeline", "catalog"]

# ──── Agent Router (page-based, like Genie) ────
def route_agent(state: GenieState) -> str:
    return state["agent_type"]  # Simple page-based routing!

# ──── Build Graph ────
def build_genie_replica():
    graph = StateGraph(GenieState)
    graph.add_node("route", route_agent_node)
    graph.add_node("notebook_agent", notebook_agent_node)
    graph.add_node("sql_agent", sql_agent_node)
    graph.add_node("catalog_agent", catalog_agent_node)
    
    graph.set_entry_point("route")
    graph.add_conditional_edges("route", route_agent, {
        "notebook": "notebook_agent",
        "sql": "sql_agent",
        "catalog": "catalog_agent",
    })
    # Each agent → END
    for agent in ["notebook_agent", "sql_agent", "catalog_agent"]:
        graph.add_edge(agent, END)
    
    return graph.compile()
```

---

## 11. Kết Luận

### ✅ Reverse Engineering: **90% Khả Thi**

| Component | OSS Replicate | Confidence |
|---|---|---|
| LLM + Function Calling | ✅ Arctic-R1 / GPT-4o | 95% |
| 14 Tools | ✅ Python functions | 95% |
| Skills System | ✅ Markdown files | 100% |
| Page-based Agent Routing | ✅ LangGraph | 90% |
| UC metadata access | ✅ UC OSS REST API | 85% |
| Agent Handoff | ✅ LangGraph state passing | 90% |
| Table Lineage | ⚠️ Cần OpenLineage | 60% |
| Table Insights | ⚠️ Cần custom build | 50% |
| **Production quality UX** | ⚠️ Cần significant effort | 70% |

### 💡 Key Takeaways

1. **Genie = LLM + 14 tools + Skills.** Không có "magic" nào cả
2. **Page-based routing, không phải intent-based** — đơn giản hơn nhiều so với multi-agent research papers
3. **Skills = dynamic prompt injection** từ markdown files
4. **UC integration = REST API calls** — UC OSS có cùng API
5. **Agent bản thân KHÔNG biết tool implementation** — black box functions
6. **LLM hallucinate capabilities** — claim tools không tồn tại khi được hỏi chung chung

### ⚠️ Honest Assessment

| Dễ replicate | Khó replicate |
|---|---|
| Tool architecture | Production UX polish |
| Skills system | Deep platform integration |
| Agent routing | Native lineage tracking |
| UC metadata access | Cross-service insights |
| SQL execution | Enterprise security hardening |

---

> **📌 Bài học lớn nhất:** Databricks Genie không phải "AI magic" — nó là **well-engineered tool-calling agent** với **deep platform integration**. Phần "deep platform integration" là lợi thế của Databricks, nhưng core architecture hoàn toàn có thể replicate bằng OSS trong **6-10 weeks**.

---

*Phân tích: April 2026 | Phương pháp: Direct probing of Genie Code Agent | Primary source: Genie self-disclosure*
