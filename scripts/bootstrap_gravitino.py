import os
from typing import Any

import requests


GRAVITINO_URL = os.getenv("GRAVITINO_URL", "http://localhost:8090").rstrip("/")
METAKE_NAME = os.getenv("GRAVITINO_METAKE", "default")
CATALOG_NAME = os.getenv("GRAVITINO_CATALOG", "postgresql")

POSTGRES_HOST = os.getenv("GRAVITINO_PG_HOST", "postgres")
POSTGRES_PORT = os.getenv("GRAVITINO_PG_PORT", "5432")
POSTGRES_DB = os.getenv("GRAVITINO_PG_DB", "kurd_retail")
POSTGRES_USER = os.getenv("GRAVITINO_PG_USER", "kurd")
POSTGRES_PASSWORD = os.getenv("GRAVITINO_PG_PASSWORD", "kurd_pass")


session = requests.Session()


def _request(method: str, path: str, **kwargs) -> dict[str, Any]:
    response = session.request(method, f"{GRAVITINO_URL}{path}", timeout=30, **kwargs)
    response.raise_for_status()
    return response.json()


def ensure_metalake() -> None:
    payload = _request("GET", "/api/metalakes")
    names = [item.get("name") for item in payload.get("metalakes", []) if isinstance(item, dict)]
    if METAKE_NAME in names:
        print(f"[ok] metalake exists: {METAKE_NAME}")
        return
    _request("POST", "/api/metalakes", json={"name": METAKE_NAME, "comment": "Kur default metalake"})
    print(f"[ok] metalake created: {METAKE_NAME}")


def _catalog_payload() -> dict[str, Any]:
    return {
        "name": CATALOG_NAME,
        "type": "RELATIONAL",
        "provider": "jdbc-postgresql",
        "comment": "Kur retail postgres catalog",
        "properties": {
            "jdbc-driver": "org.postgresql.Driver",
            "jdbc-url": f"jdbc:postgresql://{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}",
            "jdbc-user": POSTGRES_USER,
            "jdbc-password": POSTGRES_PASSWORD,
            "jdbc-database": POSTGRES_DB,
        },
    }


def ensure_catalog() -> None:
    payload = _request("GET", f"/api/metalakes/{METAKE_NAME}/catalogs")
    identifiers = payload.get("identifiers", []) if isinstance(payload, dict) else []
    existing = []
    for item in identifiers:
        if isinstance(item, dict):
            name = item.get("name")
            if name:
                existing.append(str(name))
    if CATALOG_NAME in existing:
        print(f"[ok] catalog exists: {METAKE_NAME}.{CATALOG_NAME}")
        return
    _request("POST", f"/api/metalakes/{METAKE_NAME}/catalogs", json=_catalog_payload())
    print(f"[ok] catalog ready: {METAKE_NAME}.{CATALOG_NAME}")


def verify_catalog_access() -> None:
    schemas = _request("GET", f"/api/metalakes/{METAKE_NAME}/catalogs/{CATALOG_NAME}/schemas")
    schema_items = schemas.get("identifiers", []) if isinstance(schemas, dict) else []
    schema_names = [item.get("name") for item in schema_items if isinstance(item, dict)]
    print(f"[ok] schemas visible: {schema_names[:6]}")


if __name__ == "__main__":
    ensure_metalake()
    ensure_catalog()
    verify_catalog_access()
    print("[done] Gravitino bootstrap completed")
