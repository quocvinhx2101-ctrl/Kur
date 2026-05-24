# Kur Logic Regression Internal

- Generated at (UTC): `2026-04-28T03:06:46.110149+00:00`
- Base URL: `http://localhost:8000`
- Summary: `4` passed / `0` failed / `4` skipped

## Results

- ✅ **Double approve**: {"status_codes": [200, 200], "status": "executed"}
- ✅ **Raw error masking**: {"answer": "Query failed. Please try again or refine the request.", "thread_id": "bca22186-3372-4c19-a7d4-60cdc9e57a42", "question": "Using public.order_items(product_id, net_amount), show top 5 product_id by total net_amount descending.", "sql": "SELECT * FROM not_a_table", "data": [], "columns": [], "intent": "sql_query", "latency_ms": 35, "error": "Query failed. Please try again or refine the request.", "requires_approval": false, "requires_elevated_approval": false, "policy_warning": null, "sensitive_columns": [], "requires_clarification": false, "request_id": null, "clarification_question": null, "status": "ok", "timestamp": "2026-04-28T03:06:42.189706"}
- ✅ **Failed status persisted**: {"status": "failed"}
- ✅ **Storage masking**: {"rows": [{"email": "***"}]}
- ⚠️ **Tool trace evidence**: Requires internal trace capture
- ⚠️ **Recovery JSON truncation**: Requires tool-call failure injection
- ⚠️ **MCP asyncio.run safety**: Requires loop instrumentation
- ⚠️ **SQLite busy_timeout**: Requires stress test