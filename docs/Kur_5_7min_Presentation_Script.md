# Kur Presentation Script — Extended Edition (10–13 phút)

Updated: 2026-05-06 (post-hardening Round 2 → Round 5: prompt hardening, intent classification, mandatory metric formula, composite metric search, Trino direct fallback)

**Audience:**
- Người chưa biết NL2SQL/use case này
- Giảng viên muốn thấy logic kiến trúc rõ ràng
- Team sản phẩm/kỹ thuật cần góc nhìn thực chiến
- Nhà đầu tư/sponsor muốn đánh giá rủi ro kỹ thuật và tiềm năng thực tế

**Mục tiêu:**
1. Giải thích vì sao NL2SQL khó trong doanh nghiệp — và vì sao phần lớn demo fail ở production.
2. Đặt Kur vào bối cảnh cạnh tranh thật: SOTA research + sản phẩm thị trường.
3. Nói rõ từng lớp kiến trúc của Kur — model layer, semantic layer, policy layer — và lý do chọn thứ tự ưu tiên đó.
4. Nêu thẳng điểm mạnh, điểm yếu chí tử, và giới hạn scale.
5. Trình bày demo protocol để người nghe hiểu sâu cơ chế hệ thống, không chỉ xem "magic trick".
6. Đưa ra lộ trình kỹ thuật rõ ràng để tiến từ baseline ổn định lên năng lực cạnh tranh.

**Ghi chú dùng script:**
- Chữ in thường = lời nói chính
- _(nghiêng)_ = gợi ý cử chỉ, slide cần chuyển, hoặc điểm nhấn giọng
- `[Timing]` = mốc thời gian tham khảo
- **→** = câu transition sang phần tiếp theo

---

## Abstract `[đọc nhanh – có thể bỏ qua với khán giả phổ thông]`

Trong enterprise analytics, thất bại của text-to-SQL hiếm khi đến từ cú pháp SQL; nó đến từ ba điểm gãy: sai ngữ nghĩa nghiệp vụ, rủi ro dữ liệu nhạy cảm, và thiếu cơ chế vận hành ổn định khi model/tool lỗi. Kur được thiết kế như một kiến trúc `approval-first`, `Trino-only`, `local-first` nhằm giải quyết trực diện ba điểm gãy này bằng một `layered architecture`: `model layer` (Orchestrator/Generator/Judge/MetaChat), `semantic layer` (business metrics YAML + fuzzy metric grounding), và `policy layer` (read-only validation + elevated approval). Bài trình bày lập luận rằng Kur hiện chưa ở đẳng cấp SOTA leaderboard như các hệ swarm trên Spider 2.0, cũng chưa đạt product polish như Genie/QUVI, nhưng đã chạm trạng thái thực dụng có thể triển khai giá trị thật. Bài nói chỉ ra các điểm chí tử chưa scalable và lộ trình kỹ thuật để tiến từ baseline ổn định sang năng lực cạnh tranh cao hơn.

---

## 0. Opening Hook `[0:00–1:30]`

_Mở không cần giới thiệu tên. Câu hỏi đầu tiên:_

"Bạn thử tưởng tượng: bộ phận kinh doanh gõ vào một ô chat — _'doanh thu tháng này của từng kênh là bao nhiêu?'_ — và vài giây sau họ nhận được SQL đúng, kết quả đúng, không cần mở Tableau, không cần gọi data engineer.

Nghe đơn giản. Nhưng tôi sẽ dành 12 phút tiếp theo để giải thích tại sao cái 'vài giây đó' thực ra là bài toán cực kỳ phức tạp khi đưa vào môi trường doanh nghiệp thật — và Kur đang giải nó theo hướng nào."

_Dừng. Chuyển slide._

**→ "Vậy bài toán thực sự là gì? Để tôi định nghĩa lại cho đúng."**

---

## 1. What: Bài toán thực sự là gì? `[1:30–3:00]`

### 1.1 Định nghĩa thông thường (và tại sao chưa đủ)

Mọi người hay nói: _"Text-to-SQL là dịch câu hỏi tự nhiên thành SQL."_

Định nghĩa đó đúng nhưng chưa đủ. Nó mô tả cú pháp, không mô tả bài toán thật.

### 1.2 Định nghĩa đúng cho enterprise

Trong doanh nghiệp, text-to-SQL phải đồng thời đạt **ba tiêu chí**:

- **Correctness** — Không chỉ SQL chạy được. SQL phải đúng _logic business_. `doanh_thu` theo định nghĩa của công ty này khác `revenue` theo textbook.
- **Safety** — Không vi phạm policy, không rò dữ liệu nhạy cảm ra ngoài kiểm soát.
- **Operability** — Khi model lỗi, metadata service down, network gián đoạn — hệ thống vẫn fail-safe, không crash, không mất state.

_Giơ ba ngón tay. Nhấn giọng ở "Operability"._

### 1.3 Tại sao người mới hay hiểu sai

Người mới thường nghĩ: _"Model đủ mạnh thì giải được hết."_

Thực tế: model mạnh giải được phần **cú pháp**. Ba tiêu chí trên phần lớn là bài toán **kiến trúc hệ thống** — không phải bài toán model.

Đây là lý do nhiều demo AI đẹp, nhưng khi đưa vào production thì fail trong vài tuần đầu.

**→ "Vậy bài toán cụ thể khó ở đâu? Có 4 điểm gãy chính."**

---

## 2. Why: Vì sao bài toán này khó? `[3:00–5:00]`

### 2.1 Ngữ nghĩa doanh nghiệp mơ hồ theo định nghĩa

Hỏi: _"Doanh thu tháng này là bao nhiêu?"_

Câu hỏi đơn giản. Nhưng trong database thực tế, `doanh thu` có thể là:
- `SUM(gross_amount)` — tổng trước giảm giá
- `SUM(net_amount)` — sau giảm giá
- `SUM(gross_amount) WHERE order_status = 'paid'` — chỉ đơn đã thu tiền

Tất cả đều là SQL hợp lệ. Chỉ một cái đúng với định nghĩa nội bộ của công ty đó.

LLM không biết định nghĩa nội bộ đó trừ khi bạn cho nó biết. Đây là lý do cần **semantic layer**.

### 2.2 Schema lớn và nhiễu

Spider 2.0 cho thấy môi trường thật có schema rất rộng, đa dialect, nhiều bảng liên quan chéo. Single-shot prompting — đưa cả schema vào một lần — sụp đổ khi schema quá lớn. Cần schema linking thông minh: chỉ đưa đúng bảng, đúng cột vào context.

### 2.3 Rủi ro governance

Câu hỏi business bình thường vẫn có thể chạm cột nhạy cảm: `email`, `phone`, `password`, `token`. Nếu không có policy gate rõ ràng — phát hiện, cảnh báo, yêu cầu approval cao hơn — một câu hỏi vô hại có thể vô tình expose PII. Sai một lần ở production là incident.

### 2.4 Rủi ro vận hành (thường bị bỏ qua nhất)

LLM provider lỗi. Metadata service down. DB connection timeout. Hệ thống tốt không phải là hệ thống không bao giờ lỗi — là hệ thống **lỗi một cách an toàn**: có fallback, state recovery, retry logic có kiểm soát.

_Nhìn audience._

"Bốn điểm gãy này là lý do Kur được thiết kế theo kiến trúc layered thay vì chỉ là 'LLM + SQL prompt'."

**→ "Nhưng trước khi nói Kur làm gì, hãy xem người khác đang làm gì."**

---

## 3. Related Landscape: SOTA và thị trường đang ở đâu? `[5:00–6:30]`

### 3.1 Spider 2.0 leaders — nghiên cứu nặng

Pattern chung của các hệ dẫn đầu Spider 2.0:
- **Semantic memory mạnh** — nhớ context xuyên suốt nhiều bước
- **Retrieval/schema linking tinh vi** — chỉ đưa đúng schema cần thiết vào context
- **Multi-agent planning và refinement** — một agent lập kế hoạch, agent khác viết SQL, agent khác kiểm tra
- **Sandbox execution và iterative verification** — chạy thử, nhận lỗi, sửa, lặp lại

**Điểm mạnh**: độ phủ task phức tạp cao, benchmark score ấn tượng.

**Trade-off thực tế**: kiến trúc phức tạp đáng kể, chi phí vận hành lớn, latency cao cho mỗi query, khó maintain ở production quy mô nhỏ.

### 3.2 Genie/QUVI — sản phẩm thương mại nặng

- **Genie** (Databricks): mạnh ở deep platform integration — bạn đã dùng Databricks thì Genie tích hợp rất mượt. Có governance layer curated sẵn.
- **QUVI**: nổi bật ở semantic-first design, phân tầng xử lý rất rõ.

**Điểm mạnh**: product polish, enterprise workflow mượt, go-to-market nhanh nếu đã trong ecosystem.

**Trade-off**: phụ thuộc ecosystem của vendor, ít tự do kiến trúc, không phù hợp tổ chức cần self-hosted hoặc custom governance.

### 3.3 Định vị trung thực của Kur

_Nói thẳng, không phóng đại:_

Kur không cạnh tranh trực diện với Spider 2.0 SOTA về benchmark score. Kur cũng không đủ product polish như Genie hay QUVI ở thời điểm này.

Kur chọn một vị trí khác: **baseline thực dụng có thể triển khai sớm** — an toàn trước, semantic trước, rồi mới tăng chiều sâu agentic theo roadmap có đo lường.

**→ "Vậy cụ thể Kur xây cái gì? Cho tôi nói về kiến trúc."**

---

## 4. How: Kur giải bài toán bằng kiến trúc nào? `[6:30–9:30]`

### 4.1 Toàn cảnh hệ thống

_Chuyển sang slide sơ đồ kiến trúc._

```mermaid
flowchart LR
    UI[User/Admin UI] --> API[FastAPI]
    API --> ASK[Ask Graph\nOrchestrator → Generator]
    API --> EXE[Execute Graph\nExecute → Judge]
    ASK --> SEM[Semantic Layer\nbusiness_metrics.yaml]
    ASK --> META[Metadata Service\nGravitino MCP + Trino fallback]
    EXE --> TRINO[Trino Query Engine]
    API --> STATE[(SQLite\nthreads/messages/pending/results)]
    ASK --> LLM[LLM Runtime Router\nunified or advanced mode]
    EXE --> LLM
    API --> POLICY[Policy Layer\npolicy_warning + elevated approval]
```

Hệ thống có ba lớp chính: **model layer**, **semantic layer**, và **policy layer**.

### 4.2 Model Layer — trái tim của hệ thống

_Nhấn mạnh: đây là phần quan trọng nhất về mặt thiết kế._

#### Orchestrator — phân loại và điều phối

Orchestrator là node đầu tiên xử lý câu hỏi của user. Nhiệm vụ: **phân loại intent** và **gọi tool để thu thập metadata** trước khi quyết định.

Intent được phân thành 4 loại rõ ràng:
- `sql_query` — cần lấy số liệu thực từ database
- `schema_lookup` — hỏi về cấu trúc (catalog nào, bảng nào tồn tại)
- `meta_chat` — hỏi phân tích, giải thích, so sánh kết quả, "tại sao ra số này"
- `clarification` — câu hỏi quá mơ hồ cả measure lẫn scope, cần hỏi lại

_Điểm quan trọng:_ Orchestrator không hỏi lại khi không cần thiết. Nếu metric đã rõ — ví dụ "lợi nhuận gộp" — thì mặc định là tất cả, không hỏi "sản phẩm nào?". Chỉ clarification khi cả đo lường lẫn phạm vi đều không rõ.

Tool-calling loop giới hạn: **4 iterations**, context budget **24k chars**, dedup tool calls, result cap **2000 chars** — tránh context overflow trên providers có window nhỏ.

#### Generator — sinh SQL có ràng buộc bắt buộc (Round 5)

Generator nhận từ Orchestrator: `schema_context` + `metric_context` + `column_hints`.

Điểm quan trọng nhất (cải tiến Round 5): khi metric_context không rỗng, Generator **bắt buộc dùng formula của metric** làm aggregation. Không được tự suy ra công thức khác. Không được dùng bảng khác cho phép tính đó. Caveats của metric cũng bắt buộc áp dụng.

Tại sao quan trọng? Vì nếu không có ràng buộc này, LLM "đoán hợp lý" — và đoán sai theo định nghĩa nội bộ của công ty.

SQL được validate bằng **Trino EXPLAIN** trước khi trả về user. Nếu fail, có một retry pass với error feedback.

#### Meta-Chat Node — xử lý câu hỏi phân tích

Node chuyên biệt cho pattern thường bị bỏ qua: câu hỏi phân tích và so sánh. Ví dụ: _"Tại sao lợi nhuận gộp ra hai con số khác nhau?"_ hoặc _"Nên dùng công thức nào là hợp lý hơn?"_

Những câu này không cần SQL. Chúng cần LLM giải thích dựa trên lịch sử hội thoại. Meta-Chat Node gọi LLM **free-form** — không JSON constraint, không SQL generation — chỉ trả lời ngữ nghĩa từ full conversation history.

#### Judge — tóm tắt có bằng chứng, không suy diễn

Judge chỉ được phép tóm tắt dựa trên **SQL đã execute** và **sample rows đã masking**. Không suy diễn ngoài dữ liệu. Không đề xuất SQL mới. Đây là guardrail chống hallucination ở bước cuối.

### 4.3 Semantic Layer — control plane thật, không phải tài liệu chết

Semantic layer lưu **metric definitions** — formula, synonyms, caveats cho từng business metric. Khi user hỏi "doanh thu", hệ thống tìm metric `doanh_thu`, lấy formula và caveats.

_Điểm mấu chốt:_ Admin có thể sửa metric definition trong real-time qua UI. Save → reload → hỏi lại cùng câu → SQL output thay đổi theo định nghĩa mới. Semantic layer là **runtime control plane**.

Fuzzy scoring dùng multi-field token scoring qua name + description + synonyms — tìm được "lãi gộp" khi metric name là "loi_nhuan_gop". Composite query search (Round 5): khi user trả lời clarification ngắn, hệ thống gộp 3 turns gần nhất để tìm metric — không mất context từ turns trước.

### 4.4 Policy Layer — gate trước execute, không phải sau

- Read-only guard: block tất cả DDL/DML ở AST level lẫn string level.
- Sensitive column detection: query chạm `email`, `phone`, `password`, `token`... → `requires_elevated_approval=true`, UI hiển thị warning.
- Thread ownership: mỗi message write phải verify `user_id` khớp owner của thread.

### 4.5 Metadata Fallback — không mù khi Gravitino down (Round 5)

Nếu Gravitino MCP service không available hoặc trả về empty, hệ thống **tự động fallback** sang query Trino `information_schema` trực tiếp để lấy catalog/schema/table/column metadata. Agent không bao giờ mù về schema chỉ vì một service bên ngoài down.

**→ "Bây giờ hãy xem flow end-to-end thực tế."**

---

## 5. Evidence: Flow vận hành thực tế `[9:30–10:30]`

_Chuyển sang slide sequence diagram._

```mermaid
sequenceDiagram
    participant U as User
    participant UI
    participant API
    participant O as Orchestrator
    participant G as Generator
    participant T as Trino
    participant J as Judge

    U->>UI: Hỏi câu business
    UI->>API: POST /api/chat/ask/stream
    API->>O: intent + tool-calling + metadata search
    O->>O: search_business_metric → metric_hits
    O->>O: search_tables → candidate schema
    O-->>G: schema_context + metric_context + hints
    G-->>API: SQL + request_id + requires_approval
    API-->>UI: Hiển thị SQL để user review
    Note over U,UI: User đọc SQL, bấm Approve
    U->>UI: Approve
    UI->>API: POST /api/chat/execute
    API->>T: Execute read-only SQL (validated)
    T-->>API: rows + columns
    API->>J: executed SQL + masked sample rows
    J-->>API: Grounded answer
    API-->>UI: Result + natural language answer
```

**Ba điểm then chốt:**

1. **Tách ask và execute** — user thấy SQL trước khi nó chạy. Không có "black box execute".
2. **Persisted state** — `user_id`, `thread_id`, `request_id` lưu trong SQLite. Browser reload → session vẫn còn.
3. **Resume semantics** — result đã execute được cache. Kết nối gián đoạn → lấy lại kết quả mà không execute lại.

**→ "Tôi đã nói Kur làm được gì. Bây giờ tôi sẽ nói thẳng Kur chưa làm được gì."**

---

## 6. Honest Assessment: Kur tốt ở đâu, yếu ở đâu? `[10:30–12:00]`

_Phần này phải nói thẳng. Đây là điểm khác biệt với presentation chỉ show ưu điểm._

### 6.1 Điểm mạnh thực sự (không phóng đại)

1. **Safety baseline tốt** — approval-first + read-only guardrails + word-boundary keyword check + sensitive gating + thread ownership + masked API key protection. Không phải "an toàn vì chưa ai hack" — là an toàn vì có explicit policy enforcement.

2. **Model layer trách nhiệm rõ** — mỗi node có một việc, một input format, một output contract. Khi bug xảy ra, khoanh vùng nhanh. Khi cần upgrade một node, không cascade sang node khác.

3. **Semantic grounding có thật** — metric formula từ YAML đến được Generator với ràng buộc bắt buộc (Round 5). Column hints (enum values từ metadata YAML) đến được Generator để tránh filter sai giá trị. Pipeline end-to-end, không phải concept trên giấy.

4. **Local-first, provider-agnostic** — chạy với Ollama local, OpenAI, Anthropic, Gemini, Groq. Admin có thể switch provider per-node. Phù hợp tổ chức cần self-hosted hoặc kiểm soát cost routing.

5. **Runtime hardening có bằng chứng** — 5 round hardening, hơn 25 bug fixes: crash safety, context overflow, thread security, API key protection, column hints pipeline, SQL keyword false-positive, schema TTL cache, streaming event ordering, conversation memory, meta_chat routing, intent classification, mandatory metric formula, Trino direct fallback. Kiến trúc đủ module hóa để sửa nhanh, đúng điểm, không side-effect.

6. **Conversation memory** — LangGraph checkpoint accumulate toàn bộ lịch sử. Hỏi "câu trước tôi hỏi gì?" — hệ thống trả lời đúng.

### 6.2 Điểm yếu thực sự (nói thẳng)

1. Chưa có benchmark harness chính thức — không có số định lượng để so sánh hay track cải tiến.
2. Chưa có agentic depth cao — không có planner/refiner swarm, không có sandbox execution cho multi-step SQL.
3. SQLite + monolithic frontend — giới hạn scale và maintainability khi traffic tăng.
4. Metadata quality phụ thuộc Gravitino MCP contract — có fallback nhưng fallback không thay thế được metadata quality tốt.
5. Governance enterprise còn thiếu lớp — rate limit, audit trail sâu, SLO/SLA, policy granularity theo tenant/role.
6. Auth vẫn là static credentials — chưa có identity provider integration.

### 6.3 Điểm chí tử — nếu không giải quyết thì không scale được

_Nhấn mạnh: đây là những thứ quan trọng nhất cần giải quyết tiếp theo._

**(A) Measurement gap** — Không có evaluation harness → không biết cải tiến thật hay chỉ cảm giác cải tiến. Phase 1 của roadmap là bắt buộc, không phải optional.

**(B) State scalability gap** — SQLite mạnh cho baseline single-instance. Không phải đích cuối cho high-concurrency multi-tenant.

**(C) Semantic lifecycle gap** — Có semantic YAML nhưng chưa có automation để detect drift khi schema database thay đổi. Metric formula có thể stale mà admin không biết.

**(D) Cost/latency governance gap** — Chưa có control loop tối ưu routing theo query complexity và cost budget. Mọi câu hỏi đều đi qua cùng pipeline, không phân biệt "câu đơn giản" và "câu phức tạp".

**→ "Bây giờ xem demo. Tôi sẽ giải thích cơ chế từng demo, không chỉ show kết quả."**

---

## 7. Demo Protocol — deep-dive, không phải "magic show" `[12:00–14:00]`

_Nói trước khi bật demo: mỗi demo trả lời một câu hỏi nghiên cứu cụ thể. Người nghe cần biết tại sao demo đó quan trọng, không chỉ xem kết quả._

### 7.1 Bản đồ demo

```mermaid
flowchart TD
    D1[Demo 1\nMetric Grounding] --> D2[Demo 2\nSensitive Policy Gate]
    D2 --> D3[Demo 3\nSemantic GitOps Loop]
    D3 --> D4[Demo 4\nMeta-Chat Analytical Q]
```

### 7.2 Demo 1: Metric Grounding

**Câu hỏi nghiên cứu**: _Kur có giảm đoán mò metric không?_

_Nói trước khi bật demo:_ "Nếu không có semantic grounding, LLM có thể dùng `SUM(unit_price - cost_price) FROM products` — đây là catalog margin, không phải P&L thực tế. Formula đúng là từ order_items JOIN products."

Prompt: `"lợi nhuận gộp hiện tại là bao nhiêu"`

Kỳ vọng quan sát:
- Orchestrator tìm metric `loi_nhuan_gop` từ semantic layer.
- Generator dùng đúng formula trong metric — không tự nghĩ.
- Caveats "bắt buộc JOIN order_items với products" được áp dụng.
- SQL đi qua approval gate trước execute.

### 7.3 Demo 2: Sensitive Policy Gate

**Câu hỏi nghiên cứu**: _Kur có enforce policy khi chạm sensitive data không?_

_Nói trước:_ "Câu hỏi này hoàn toàn có thể là câu hỏi business hợp lệ. Nhưng nó chạm PII column. Hệ thống phải phát hiện và cảnh báo trước khi user bấm execute."

Prompt: `"show me email and phone of top 10 customers by revenue"`

Kỳ vọng quan sát:
- Ask response có `requires_elevated_approval=true`.
- UI hiển thị policy warning rõ, nút Approve đổi trạng thái.
- User phải quyết định có muốn tiếp tục — không bị execute ngầm.

_Điểm kỹ thuật:_ Detection là keyword-based trên column names. Simple nhưng đủ effective cho governance cơ bản.

### 7.4 Demo 3: Semantic GitOps Feedback Loop

**Câu hỏi nghiên cứu**: _Semantic layer có phải runtime control plane thật không?_

Thao tác:
1. Admin vào semantic editor → sửa formula của metric `doanh_thu` — thêm filter `WHERE order_status = 'paid'`.
2. Save → semantic reload.
3. User hỏi lại: `"doanh thu tháng này"`

Kỳ vọng quan sát:
- SQL output thay đổi theo semantic definition mới — có thêm `WHERE order_status = 'paid'`.
- Không cần deploy lại, không cần restart service.
- Chứng minh: semantic là **runtime control**, không phải tài liệu chết.

### 7.5 Demo 4: Meta-Chat — Câu hỏi phân tích

**Câu hỏi nghiên cứu**: _Kur có xử lý đúng câu phân tích không, tránh run SQL thừa?_

Prompt (sau khi đã có kết quả lợi nhuận gộp): `"tại sao lúc đầu bạn đưa ra công thức khác? Giải thích sự khác biệt"`

Kỳ vọng quan sát:
- Orchestrator classify `intent=meta_chat`.
- **Không run thêm SQL nào**.
- Meta-Chat Node trả lời giải thích dựa trên lịch sử hội thoại.

_Tại sao quan trọng:_ Nếu câu phân tích bị route thành `sql_query`, hệ thống sẽ run SQL lại không cần thiết và đưa ra câu trả lời lạc đề.

---

## 8. Định vị cạnh tranh `[14:00–15:00]`

_Chuyển sang slide bảng so sánh. Đọc nhanh, không cần giải thích từng ô._

### 8.1 So với Spider 2.0 SOTA

| Tiêu chí | Spider 2.0 SOTA | Kur |
|----------|----------------|-----|
| Benchmark coverage | Cao | Chưa đo |
| Schema linking depth | Rất cao | Token-based, adequate |
| Multi-agent depth | Cao (swarm) | Layered 4 nodes |
| Operability / self-hosted | Khó | Tốt |
| Safety/policy layer | Ít focus | Core design |
| Cost per query | Cao | Thấp hơn |

Kur chưa đạt chiều sâu reasoning như top swarm systems. Nhưng có cấu trúc phân tầng đúng hướng để extend từng bước mà không rewrite.

### 8.2 So với Genie/QUVI

| Tiêu chí | Genie/QUVI | Kur |
|----------|-----------|-----|
| Product polish | Cao | MVP |
| Platform integration | Deep (vendor-specific) | Agnostic |
| Custom governance | Hạn chế | Fully customizable |
| Self-hosted | Không/hạn chế | Có |
| Time-to-value trong ecosystem | Nhanh nếu đã dùng vendor | Nhanh cho custom stack |

### 8.3 Kết luận định vị (không tô màu hồng)

Kur hiện đang ở **"sweet point thực dụng triển khai sớm"** — không phải "sweet point hiệu năng đỉnh".

An toàn hơn, kiểm soát hơn, đủ để tạo giá trị thật nếu chọn đúng use case: tổ chức cần self-hosted, cần custom governance, hoặc cần kiểm soát chi phí LLM.

**→ "Từ điểm này, để đi tiếp cần làm gì?"**

---

## 9. Roadmap kỹ thuật `[15:00–16:00]`

```mermaid
flowchart LR
    P0[Hiện tại\nSafe baseline] --> P1[Phase 1\nMeasurement]
    P1 --> P2[Phase 2\nRetrieval uplift]
    P2 --> P3[Phase 3\nAgentic depth]
    P3 --> P4[Phase 4\nScale + governance]
```

### Phase 1 — Measurement first (bắt buộc làm trước)

_Không có số thì không biết mình đang tiến hay đứng yên._

Thiết lập benchmark nội bộ với KPI bắt buộc:
- **SQL correctness rate** — % câu hỏi sinh SQL đúng logic business (cần ground truth labeling)
- **Metric grounding precision** — % câu hỏi có metric intent được resolve đúng metric
- **False clarification rate** — % câu hỏi bị hỏi lại không cần thiết
- **Elevated-policy precision** — % câu hỏi sensitive bị detect đúng
- **p95 latency** cho ask và execute path riêng biệt

### Phase 2 — Retrieval và schema-linking quality

Cải thiện table candidate ranking — từ token scoring đơn giản sang embedding-based hoặc hybrid retrieval. Mục tiêu: giảm false clarification và false SQL, tăng coverage với schema phức tạp.

### Phase 3 — Agentic refinement có kiểm soát

Thêm loop sửa SQL theo validation/runtime feedback. **Giữ safety gate như invariant** — không hy sinh policy để đổi điểm số. Tăng depth có thể làm slow và đắt hơn — cần measurement từ Phase 1 để biết trade-off có xứng đáng không.

### Phase 4 — Scale và governance

- Tách state layer khỏi SQLite cho high-concurrency.
- Rate limiting, audit log chi tiết, policy engine granular theo tenant/role.
- SLO/SLA rõ ràng cho ask và execute path.
- Semantic lifecycle automation: detect drift khi schema thay đổi.

---

## 10. Closing Statement `[16:00–17:00]`

_Nói chậm, rõ ràng. Đây là phần người nghe nhớ lâu nhất._

---

"Tôi muốn kết bằng một nhận xét trung thực.

Kur không cố thắng bằng một model lớn nhất. Kur chọn thắng bằng **thứ tự ưu tiên đúng**: semantic trước để đảm bảo correctness, policy trước để đảm bảo safety, rồi mới đến agentic depth để tăng coverage.

Hôm nay, Kur chưa phải hệ thống SOTA leaderboard. Chưa đạt độ hoàn thiện thương mại như Genie hay QUVI. Tôi không che giấu điều đó.

Nhưng Kur đã vượt qua điểm mù quan trọng nhất mà nhiều hệ thống AI bị kẹt ở đó: **từ demo hoạt động trong lab sang hệ thống vận hành có trách nhiệm trong môi trường thực**.

5 round hardening vừa rồi — với hơn 25 bug fix bao gồm crash safety, context overflow, thread security, API key protection, column hints pipeline, SQL keyword false-positive, schema cache TTL, conversation memory, meta-chat routing, intent classification, mandatory metric formula, và Trino direct fallback — không phải là sửa bug nhỏ. Đó là bằng chứng rằng kiến trúc này đủ module hóa để: phát hiện lỗi đúng lớp, sửa đúng điểm, không side-effect sang module khác.

Từ nền này, con đường tiến đến scale không còn là bài toán mò đường. Nó là bài toán **thực thi kỹ thuật có đo lường, theo roadmap rõ ràng**."

_Dừng. Không nói thêm. Để silence tạo hiệu ứng._

---

## 11. Q&A chuẩn bị sẵn `[dự phòng]`

**Q1: Kur có phải multi-agent SOTA không?**
> Chưa. Kur là layered orchestration 4 nodes (Orchestrator/Generator/Judge/MetaChat), ưu tiên ổn định và kiểm soát trước khi tăng depth. Roadmap Phase 3 mới bắt đầu đi vào agentic refinement.

**Q2: Vì sao không đi thẳng swarm architecture từ đầu?**
> Swarm tốt hơn về coverage nhưng đắt hơn, chậm hơn, và khó vận hành hơn ở quy mô nhỏ. Trade-off cost/latency/operability chưa tối ưu cho giai đoạn MVP. Kur chọn progressive hardening — xây nền vững trước, tăng depth sau khi có measurement.

**Q3: Điểm yếu chí tử nhất lúc này là gì?**
> Measurement gap. Không có evaluation harness chuẩn thì mọi cải tiến đều là định tính. Phase 1 của roadmap không phải option — là bắt buộc.

**Q4: Semantic layer có đủ robust cho schema lớn không?**
> Hiện tại semantic YAML được admin quản lý thủ công. Không có automation để detect drift khi schema database thay đổi. Đây là Semantic Lifecycle Gap — được ghi nhận rõ trong roadmap Phase 4.

**Q5: LLM provider nào cho kết quả tốt nhất với Kur?**
> Phụ thuộc node. Orchestrator cần reasoning + tool-calling tốt (GPT-4o, Claude 3.5 Sonnet hoạt động tốt). Generator cần instruction-following chặt (Gemini Flash, Qwen cho local). Judge cần summarization ngắn gọn — model nhỏ hơn đủ dùng. Admin có thể route khác nhau cho từng node trong advanced mode.

**Q6: Tại sao dùng Trino thay vì PostgreSQL trực tiếp?**
> Trino là query federation engine — có thể query nhiều data source khác nhau (PostgreSQL, S3, Iceberg, Hive...) qua một interface duy nhất. Kur thiết kế xung quanh Trino để không bị lock-in vào một data store cụ thể. Đây là lựa chọn kiến trúc, không phải lựa chọn performance.

**Q7: Kur có thể scale lên production với 100+ concurrent users không?**
> Với SQLite single-file state và monolithic FastAPI, giới hạn concurrency là một trong các điểm chí tử đã được ghi nhận. Phase 4 của roadmap xử lý vấn đề này. Kur hiện phù hợp nhất cho pilot/team-scale deployment, không phải high-concurrency SaaS.

**Q8: Vậy có nên đầu tư tiếp không?**
> Có, nếu: (a) đi theo roadmap có đo lường — Phase 1 phải là ưu tiên đầu tiên; (b) giữ kiến trúc phân tầng hiện tại làm nền tảng; (c) chọn use case phù hợp với giới hạn hiện tại. Không nên nếu kỳ vọng jump thẳng vào enterprise-scale production không qua Phase 1–2.
