import re
import unicodedata

import yaml

from app.core.config import METADATA_HINTS_PATH
from app.services.sqlite_store import get_connection

DEFAULT_METRICS = {
    "metrics": [
        {
            "name": "doanh_thu",
            "description": "Tong doanh thu duoc tinh bang SUM(amount).",
            "formula": "SUM(amount)",
            "dimensions": ["month", "customer_id"],
            "synonyms": ["doanh thu", "revenue", "sales"],
            "grain": "transaction",
            "caveats": ["Can co cot amount va cot ngay giao dich."],
        },
        {
            "name": "doanh_thu_thuan",
            "description": "Tong doanh thu sau giam gia.",
            "formula": "SUM(amount - discount)",
            "dimensions": ["month", "customer_id"],
            "synonyms": ["net revenue", "doanh thu thuan"],
            "grain": "transaction",
            "caveats": ["Can co cot amount va discount."],
        },
        {
            "name": "so_don_hang",
            "description": "Dem so don hang.",
            "formula": "COUNT(*)",
            "dimensions": ["day", "month", "status"],
            "synonyms": ["orders", "order count", "so don"],
            "grain": "order",
            "caveats": ["Loc status neu can chi don hoan tat."],
        },
        {
            "name": "gia_tri_don_trung_binh",
            "description": "Gia tri don hang trung binh.",
            "formula": "AVG(amount)",
            "dimensions": ["month", "customer_id"],
            "synonyms": ["aov", "average order value"],
            "grain": "order",
            "caveats": ["Khong tron don huy neu khong muon."],
        },
        {
            "name": "ty_le_huy_don",
            "description": "Ty le don hang bi huy.",
            "formula": "SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) / COUNT(*)",
            "dimensions": ["month", "channel"],
            "synonyms": ["cancel rate", "ty le huy"],
            "grain": "order",
            "caveats": ["Dam bao status co gia tri cancelled."],
        },
        {
            "name": "ty_le_hoan_tien",
            "description": "Ty le don hang bi refund.",
            "formula": "SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) / COUNT(*)",
            "dimensions": ["month", "channel"],
            "synonyms": ["refund rate", "ty le refund"],
            "grain": "order",
            "caveats": ["Dam bao status co gia tri refunded."],
        },
        {
            "name": "doanh_thu_theo_danh_muc",
            "description": "Tong doanh thu theo danh muc san pham.",
            "formula": "SUM(amount)",
            "dimensions": ["category", "month"],
            "synonyms": ["revenue by category"],
            "grain": "order",
            "caveats": ["Can join bang products de lay category."],
        },
        {
            "name": "khach_hang_moi",
            "description": "So khach hang moi theo thoi gian.",
            "formula": "COUNT(DISTINCT customer_id)",
            "dimensions": ["month"],
            "synonyms": ["new customers"],
            "grain": "customer",
            "caveats": ["Can dinh nghia lan dau mua hang."],
        },
        {
            "name": "doanh_thu_theo_khu_vuc",
            "description": "Tong doanh thu theo khu vuc khach hang.",
            "formula": "SUM(amount)",
            "dimensions": ["region", "month"],
            "synonyms": ["revenue by region"],
            "grain": "order",
            "caveats": ["Can join bang customers va regions."],
        },
        {
            "name": "ty_le_giam_gia_trung_binh",
            "description": "Ty le giam gia trung binh tren don hang.",
            "formula": "AVG(discount / NULLIF(amount, 0))",
            "dimensions": ["month", "channel"],
            "synonyms": ["avg discount rate"],
            "grain": "order",
            "caveats": ["Can xu ly amount = 0."],
        },
        {
            "name": "san_pham_ban_chay",
            "description": "Top san pham ban chay theo so luong.",
            "formula": "SUM(quantity)",
            "dimensions": ["product_id", "month"],
            "synonyms": ["best sellers", "top products"],
            "grain": "order_item",
            "caveats": ["Can join bang products neu can ten san pham."],
        },
    ]
}

DEFAULT_METADATA_HINTS = {
    "columns": [
        {
            "table": "postgresql.public.orders",
            "column": "status",
            "visibility": "visible",
            "enum_values": ["paid", "pending", "cancelled", "refunded", "failed"],
            "description": "Trang thai don hang",
        }
    ]
}


SEMANTIC_KEY = "business_metrics"


def ensure_semantic_files():
    _ensure_semantic_store()
    if not METADATA_HINTS_PATH.exists():
        METADATA_HINTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(METADATA_HINTS_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(DEFAULT_METADATA_HINTS, f, sort_keys=False, allow_unicode=True)


def _ensure_semantic_store():
    with get_connection() as conn:
        row = conn.execute("SELECT content FROM semantic_store WHERE key = ?", (SEMANTIC_KEY,)).fetchone()
        if row and row[0]:
            try:
                current = yaml.safe_load(row[0]) or {"metrics": []}
            except Exception:
                current = {"metrics": []}
            current_metrics = current.get("metrics") if isinstance(current.get("metrics"), list) else []
            current_names = {str(item.get("name")) for item in current_metrics if isinstance(item, dict)}
            merged = list(current_metrics)
            for metric in DEFAULT_METRICS.get("metrics", []):
                if isinstance(metric, dict) and metric.get("name") not in current_names:
                    merged.append(metric)
            if merged != current_metrics:
                content = yaml.safe_dump({"metrics": merged}, sort_keys=False, allow_unicode=True)
                conn.execute(
                    "UPDATE semantic_store SET content = ?, updated_at = datetime('now') WHERE key = ?",
                    (content, SEMANTIC_KEY),
                )
            return
        content = yaml.safe_dump(DEFAULT_METRICS, sort_keys=False, allow_unicode=True)
        conn.execute(
            "INSERT OR REPLACE INTO semantic_store (key, content, updated_at) VALUES (?, ?, datetime('now'))",
            (SEMANTIC_KEY, content),
        )


def _load_semantic_text() -> str:
    _ensure_semantic_store()
    with get_connection() as conn:
        row = conn.execute("SELECT content FROM semantic_store WHERE key = ?", (SEMANTIC_KEY,)).fetchone()
    return row[0] if row and row[0] else yaml.safe_dump(DEFAULT_METRICS, sort_keys=False, allow_unicode=True)


def _save_semantic_text(raw_text: str):
    parsed = yaml.safe_load(raw_text) or {"metrics": []}
    content = yaml.safe_dump(parsed, sort_keys=False, allow_unicode=True)
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO semantic_store (key, content, updated_at) VALUES (?, ?, datetime('now'))",
            (SEMANTIC_KEY, content),
        )


def load_metrics_text() -> str:
    ensure_semantic_files()
    return _load_semantic_text()


def load_metrics() -> dict:
    ensure_semantic_files()
    return yaml.safe_load(_load_semantic_text()) or {"metrics": []}


def save_metrics(raw_text: str):
    _save_semantic_text(raw_text)


def load_metadata_hints() -> dict:
    ensure_semantic_files()
    with open(METADATA_HINTS_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {"columns": []}


def _normalize_text(value: str) -> str:
    lowered = str(value or "").lower()
    folded = unicodedata.normalize("NFKD", lowered).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9_]+", " ", folded).strip()


def _token_set(value: str) -> set[str]:
    return {token for token in _normalize_text(value).split() if token}


def _metric_score(query: str, metric: dict) -> int:
    query_norm = _normalize_text(query)
    if not query_norm:
        return 0
    query_tokens = _token_set(query_norm)

    name = str(metric.get("name", ""))
    description = str(metric.get("description", ""))
    synonyms = [str(item) for item in (metric.get("synonyms") or []) if str(item).strip()]
    candidates = [name, description, *synonyms]

    score = 0
    for item in candidates:
        normalized = _normalize_text(item)
        if not normalized:
            continue
        if query_norm == normalized:
            score += 8
        elif query_norm in normalized or normalized in query_norm:
            score += 5
        item_tokens = _token_set(normalized)
        overlap = query_tokens.intersection(item_tokens)
        if overlap:
            score += len(overlap) * 2
        if normalized.startswith(query_norm):
            score += 1
    return score


def search_business_metric(keyword: str) -> list[dict]:
    query = (keyword or "").strip()
    metrics = load_metrics().get("metrics", [])
    scored_hits = []
    for metric in metrics:
        if not isinstance(metric, dict):
            continue
        score = _metric_score(query, metric)
        if score > 0:
            scored_hits.append((score, metric))
    scored_hits.sort(key=lambda item: item[0], reverse=True)
    return [metric for _, metric in scored_hits[:5]]
