# Kur Platform — Slide Deck (12 slides → Demo)

> **Mục đích**: Outline nội dung từng slide để paste vào Canva.
> Mỗi slide ghi rõ: tiêu đề, nội dung hiển thị, và ghi chú nói.
> Thời lượng: ~7–8 phút slides + 3–5 phút demo.

---

## Slide 1 — Title

**Hiển thị:**

```
KUR
Enterprise Text-to-SQL Platform

Trino-only · Approval-first · Local-first

[Tên bạn] — [Ngày]
```

**Ghi chú nói:** Chào, giới thiệu tên, chuyển slide nhanh.

---

## Slide 2 — Agenda

**Hiển thị:**

```
  01   Overview
       Bài toán · Vì sao khó · SOTA · Sản phẩm thương mại

  02   KUR
       Kiến trúc · Semantic Layer · Policy · Đánh giá

  03   Live Demo
```

**Ghi chú nói:** "Tôi chia làm ba phần. Phần 1 đặt bài toán vào bối cảnh thực — SOTA đang ở đâu, thương mại đang làm gì. Phần 2 đi sâu vào Kur. Phần 3 demo trực tiếp."

---

## Slide 3 — Bài toán: tưởng dễ, thực tế cực khó

**Hiển thị:**

```
"Doanh thu tháng này của từng kênh là bao nhiêu?"

    ↓  vài giây  ↓

SQL đúng → kết quả đúng → không cần Tableau, không cần gọi DE.

Nhưng doanh nghiệp yêu cầu đồng thời:

  ① Correctness     đúng logic business, không chỉ cú pháp
  ② Safety          không rò PII, tuân thủ policy
  ③ Operability     LLM lỗi, MCP down → fail-safe, không mất state
```

**Ghi chú nói:** "Bài toán trông đơn giản — gõ câu hỏi, nhận SQL. Nhưng trong doanh nghiệp thật, model mạnh chỉ giải được cú pháp. Ba tiêu chí còn lại là bài toán kiến trúc."

---

## Slide 4 — Vì sao khó: 4 điểm gãy

**Hiển thị:**

```
❶  Ngữ nghĩa mơ hồ
   "doanh thu" = gross? net? chỉ đơn paid?
   "đội tôi" = phòng ban nào? chi nhánh nào?

❷  Schema lớn & nhiễu
   Doanh nghiệp thật: 500–1000+ cột, nested, semi-structured.
   Single-shot prompting sụp.

❸  Governance
   Câu hỏi vô hại có thể chạm PII (email, phone…)

❹  Vận hành
   LLM lỗi, metadata service down, DB timeout → cần fail-safe
```

**Ghi chú nói:** Nhấn mạnh ❶ — semantic ambiguity là nguyên nhân #1 khiến SQL sai logic. Ví dụ từ DAQUV: "Hãy cho tôi xem hiệu suất của nhóm tôi tháng này" — 3 tầng mơ hồ: thực thể, chỉ số, thời gian.

---

## Slide 5 — SOTA: Spider 2.0 Leaderboard (3 Tracks)

**Hiển thị:**

> Spider 2.0 — chuẩn đối sánh NL2SQL khắt khe nhất hiện tại
> 632 bài toán · schema 1000+ cột · đa nền tảng · ⚠️ OpenAI o1 đơn lẻ chỉ đạt 21%

**Track 1 — Snow** (547 tác vụ · Snowflake · phương ngữ chuyên biệt)

| Hạng | Hệ thống | Điểm | Kiến trúc |
|------|----------|------|-----------|
| #1 | Genloop Sentinel v2 Pro | 96.70 | Knowledge Graph + Unified Business Memory |
| #2 | Native mini | 96.53 | Haskell type checker + bridge |
| #3 | QUVI-3 + Gemini-3-pro | 94.15 | 3-tier: Semantic → SMQ → Rule Engine |
| #5 | Prism Swarm (Paytm) | 90.49 | Multi-agent swarm + sandbox |

**Track 2 — Lite** (547 tác vụ · BigQuery + Snowflake + SQLite · đa phương ngữ)

| Hạng | Hệ thống | Điểm | Kiến trúc |
|------|----------|------|-----------|
| #1 | Native mini | 92.50 | Haskell native integration |
| #3 | QUVI-2.3 + Claude-Opus-4.5 | 65.81 | Semantic Layer + dialect-independent SMQ |
| #5 | ReFoRCE + o3 | 55.21 | Compression + majority-vote consensus |

**Track 3 — DBT** (68 tác vụ · DuckDB + dbt · tác tử tự trị cấp repo)

| Hạng | Hệ thống | Điểm | Kiến trúc |
|------|----------|------|-----------|
| #1 | Databao Agent (JetBrains) | — | Local-first SDK + Ollama/GPT-4o |
| Top 8 | DAQUV_QUVI_Agent | 17.65 | Agentic loop + file manipulation |

**Ghi chú nói:** "Spider 2.0 có 3 track. Snow: SQL phải chính xác 100% trên Snowflake — Genloop dẫn đầu nhờ knowledge graph. Lite: phải chạy được trên cả BigQuery, Snowflake, SQLite — QUVI tách SQL khỏi phương ngữ bằng SMQ nên thích ứng tốt. DBT: khó nhất — agent phải đọc codebase, sửa YAML, chạy dbt build. Điểm chung: không hệ thống nào dùng LLM trần — tất cả đều có kiến trúc phân tầng."

---

## Slide 6 — Sản phẩm thương mại: Genie & Cortex Analyst

**Hiển thị:**

```
                  Databricks Genie          Snowflake Cortex Analyst
  ──────────────────────────────────────────────────────────────
  Kiến trúc       LLM + 14 tools            LLM + YAML Semantic Model
                  + Skills (markdown)        + Verified Query Repo

  Metadata        Unity Catalog deep        YAML khai báo tay
  Safety          RBAC kế thừa platform     Dữ liệu không rời Snowflake
  Schema limit    ≤ 30 bảng/space           Khai báo YAML thủ công
  Latency         Thấp                      < 10 giây (tối ưu)

  ⚠️ Vendor lock-in: dữ liệu phải nằm trong hệ sinh thái
  ⚠️ Genie thực tế đơn giản hơn nhiều so với marketing
     (14 tools, page-based routing, skills = markdown files)
```

**Ghi chú nói:** "Thương mại có 2 ông lớn. Genie tích hợp sâu Unity Catalog — nhưng qua reverse engineering, kiến trúc core chỉ là LLM + 14 tool functions + markdown skills. Cortex Analyst dùng YAML semantic model — giống triết lý Kur. Cả hai đều vendor lock-in."

---

## Slide 7 — Kur: Định vị & Kiến trúc tổng quan

**Hiển thị:**

> **Chèn hình: `Kur_platform_architeture.png`** (chiếm ~70% slide)

Tiêu đề nhỏ góc trên: `KUR — System Architecture`

Dòng nhỏ phía dưới:
```
Open-source stack · Self-hosted · Provider-agnostic (5 LLM)
Triết lý: Semantic trước → Safety trước → Agentic depth sau
```

**Ghi chú nói:** "Đây là Kur. 5 layers: Browser → FastAPI Gateway → LangGraph Agent → Metadata + LLM → Trino + PostgreSQL. Toàn bộ self-hosted, không vendor lock-in. Dùng được Ollama, OpenAI, Anthropic, Gemini, Groq — chuyển đổi runtime."

---

## Slide 8 — AI Layer: Ask / Execute Flow

**Hiển thị:**

> **Chèn hình: `AI_layer.png`** (chiếm ~70% slide)

Tiêu đề nhỏ góc trên: `Agentic Layer — Ask & Execute`

3 bullet bên dưới:
```
• Ask: Orchestrator → intent routing → Generator sinh SQL → Pending (chờ approve)
• Execute: sau approve → chạy Trino → Judge tóm tắt kết quả
• User luôn thấy SQL trước khi nó chạy
```

**Ghi chú nói:** "Zoom vào trái tim. Ask flow: Orchestrator phân loại intent — gọi tools metadata — nếu sql_query thì Generator sinh SQL — SQL vào hàng chờ. User review, approve, rồi mới execute. Tách Ask/Execute = approval-first."

---

## Slide 9 — Semantic Layer: không phải tài liệu chết

**Hiển thị:**

```
Semantic Layer = Runtime Control Plane

  business_metrics.yaml
  ┌──────────────────────────────────────────────┐
  │  - name: loi_nhuan_gop                       │
  │    formula: SUM((unit_price - cost_price)     │
  │             * quantity)                       │
  │    caveats: [bắt buộc JOIN order_items        │
  │              với products]                    │
  │    synonyms: [lãi gộp, gross profit]          │
  └──────────────────────────────────────────────┘

  Admin sửa metric → Save → Hỏi lại cùng câu → SQL đổi ngay.
  Không deploy, không restart.

  So sánh:  QUVI dùng SMQ trung gian · Cortex dùng YAML
            Kur dùng YAML + fuzzy grounding trực tiếp
```

**Ghi chú nói:** "Semantic layer quyết định SQL đúng hay sai. QUVI dùng 3-tier với SMQ trung gian — rất mạnh nhưng phức tạp. Cortex dùng YAML. Kur cũng dùng YAML — admin sửa formula trên UI, save, hỏi lại cùng câu hỏi, SQL sinh ra đổi theo. Runtime control plane thật, không phải doc chết."

---

## Slide 10 — Policy & Safety

**Hiển thị:**

```
Policy Layer — Gate trước execute, không phải sau

  ✓  Read-only SQL guard        AST (SQLGlot) + keyword blocklist + EXPLAIN
  ✓  Sensitive column detect    email, phone, password → elevated approval
  ✓  Thread ownership           user_id verify trước mỗi write
  ✓  API key protection         Masked values — không ghi đè key thật
  ✓  Judge grounding            Chỉ tóm tắt từ data thật, không suy diễn

  5 rounds hardening · 25+ bugs fixed
  crash safety · context overflow · memory dedup · keyword false-positive

  So sánh:  Genie → RBAC kế thừa platform (có sẵn)
            Cortex → dữ liệu không rời Snowflake
            Kur → tự xây guard, nhưng full control
```

**Ghi chú nói:** "Safety là thiết kế lõi. Genie có RBAC sẵn từ Databricks — Kur phải tự xây nhưng bù lại full control. Read-only guard ở AST level. Query chạm PII thì UI cảnh báo elevated approval. 5 round hardening, 25+ bug fix."

---

## Slide 11 — Honest Assessment

**Hiển thị:**

```
       ✅ Điểm mạnh                      ⚠️ Điểm yếu

 Safety baseline tốt               Chưa có benchmark harness
 Semantic grounding thật            Chưa có agentic depth cao
 Provider-agnostic (5 LLM)            (QUVI: 3-tier, Prism: swarm)
 Approval-first = governance        SQLite giới hạn scale
 Full self-hosted control           Static credentials

              🔴 Measurement gap
    Không có số → không biết đang tiến hay đứng yên.
    Phase 1 bắt buộc: SQL correctness rate, p95 latency.
```

**Ghi chú nói:** "Nói thẳng. Kur có safety tốt, semantic grounding thật — nhưng agentic depth chưa sánh QUVI hay Prism. Điểm chí tử: chưa có benchmark. Phase 1 bắt buộc phải giải measurement gap trước."

---

## Slide 12 — Closing → Demo

**Hiển thị:**

```
QUVI thắng bằng 3-tier architecture.
Genie thắng bằng platform integration.

Kur thắng bằng thứ tự ưu tiên đúng:

    Semantic trước → Safety trước → Agentic depth sau.

Self-hosted · Open-source · Full control

─────────────────────────────────────────

                    LIVE DEMO →
```

**Ghi chú nói:** "Kur chưa phải SOTA — chưa thắng benchmark. Nhưng đã vượt qua điểm mù quan trọng nhất: từ demo lab sang hệ thống vận hành có trách nhiệm. Semantic trước, safety trước, rồi mới scale. Bây giờ demo."

---

## Phụ lục — Demo Protocol (không cần slide)

| # | Demo | Mục đích | Prompt gợi ý |
|---|------|----------|---------------|
| 1 | Metric Grounding | YAML → SQL đúng formula | `"lợi nhuận gộp hiện tại là bao nhiêu"` |
| 2 | Sensitive Policy | Elevated approval khi chạm PII | `"show me email and phone of top 10 customers"` |
| 3 | Semantic GitOps | Sửa metric → hỏi lại → SQL đổi | Admin sửa `doanh_thu` → thêm `WHERE status='paid'` |
| 4 | Meta-Chat | Không run SQL thừa | `"tại sao lúc đầu bạn đưa ra công thức khác?"` |

---

## Checklist trước buổi thuyết trình

- [ ] Pull model Ollama nếu demo local (`ollama pull qwen2.5:3b`)
- [ ] `docker compose up -d --build` và verify tất cả service healthy
- [ ] Test nhanh 1 câu ask + execute trước khi lên sân khấu
- [ ] Mở sẵn tab: Kur UI (8501), Trino UI (8082), Phoenix (6006)
- [ ] Canva slides đã paste xong + test chuyển slide
- [ ] Backup: screenshot kết quả demo phòng trường hợp demo fail live
