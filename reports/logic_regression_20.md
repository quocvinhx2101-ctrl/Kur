# Kur Logic Regression (20 Issues)

- Generated at (UTC): `2026-04-28T03:56:35.064205+00:00`
- Base URL: `http://localhost:8501`
- Summary: `3` passed / `0` failed / `16` skipped

## Results

- ✅ **History persistence**: {"thread_id": "logic-history-1777348585", "messages": 4, "first": "schema_lookup", "second": "schema_lookup"}
- ✅ **Stream persistence**: {"thread_id": "logic-stream-1777348589", "messages": 1}
- ✅ **Double approve**: {"status_codes": [200, 200], "results": [[200, {"answer": "", "thread_id": null, "question": "", "sql": null, "data": null, "columns": null, "intent": "sql_query", "latency_ms": 35, "error": "Request is already in progress or expired", "requires_approval": false, "requires_elevated_approval": false, "policy_warning": null, "sensitive_columns": [], "requires_clarification": false, "request_id": null, "clarification_question": null, "status": "ok", "timestamp": "2026-04-28T03:56:32.165732"}], [200, {"answer": "Ket qua la 5 san pham co tong net_amount cao nhat la:\n\n1. product_id: 34779, total_net_amount: 9919.95\n2. product_id: 8637, total_net_amount: 9919.91\n3. product_id: 15678, total_net_amount: 9919.81\n4. product_id: 22155, total_net_amount: 9919.69\n5. product_id: 42501, total_net_amount: 9919.69\n\nDay la ket qua duoc sap xep giam dan theo tong net_amount cua moi san pham.", "thre
- ⚠️ **PII masking**: No request_id (ask did not prepare SQL)
- ⚠️ **LLM tool evidence priority**: Not directly observable via API
- ⚠️ **Metric hits intent override**: Requires deterministic LLM behavior
- ⚠️ **Judge conversation context**: Requires prompt inspection
- ⚠️ **Raw Trino error masking**: Needs forced execution error
- ⚠️ **Schema evidence from get_schema tools**: Requires internal tool trace
- ⚠️ **validate_trino_syntax signal**: Requires internal tool trace
- ⚠️ **metric_hits SQL evidence**: Requires internal tool trace
- ⚠️ **MCP asyncio.run safety**: Requires async loop instrumentation
- ⚠️ **SQLite busy_timeout**: Requires concurrency stress test
- ⚠️ **Recovery JSON truncation**: Requires tool-call failure injection
- ⚠️ **Ollama unload policy**: Requires runtime profiling
- ⚠️ **Tool calling disabled flag**: Requires internal tool trace
- ⚠️ **Metadata caching**: Requires MCP call counting
- ⚠️ **Validate double round-trip**: Requires Trino trace comparison
- ⚠️ **Legacy shims usage**: Requires codebase usage scan