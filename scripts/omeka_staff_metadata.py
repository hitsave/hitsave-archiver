"""Staff-only Omeka item metadata (preservation URIs, not shown to anonymous users)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import requests

try:
    import psycopg
    import yaml
except ImportError:
    psycopg = None  # type: ignore[assignment,misc]
    yaml = None  # type: ignore[assignment,misc]


class OmekaItemApi(Protocol):
    @staticmethod
    def api_url(base: str, path: str, creds: dict) -> str: ...

    @staticmethod
    def resolve_property_id(
        session: requests.Session, base: str, creds: dict, term: str
    ) -> int: ...

    @staticmethod
    def patch_item_rdf_values(
        session: requests.Session,
        base: str,
        creds: dict,
        item_id: int,
        updates: dict[str, list],
        *,
        item_body: dict | None = None,
    ) -> dict[str, list]: ...


def aip_s3_uri(*, bucket: str, storage_prefix: str) -> str:
    """Full s3 URI for an unpacked AIP tree (ledger aip_wasabi_prefix)."""
    bucket = bucket.strip()
    prefix = storage_prefix.strip().strip("/")
    if not bucket or not prefix:
        raise ValueError("bucket and storage_prefix required")
    return f"s3://{bucket}/{prefix}/"


def uri_value_row(property_id: int, uri: str, *, is_public: bool) -> dict[str, Any]:
    return {
        "property_id": property_id,
        "type": "uri",
        "@id": uri,
        "is_public": is_public,
    }


def is_wasabi_s3_uri(uri: str) -> bool:
    return str(uri or "").strip().lower().startswith("s3://")


def filter_bibo_uri_public(item_body: dict) -> dict[str, list] | None:
    """Drop Wasabi s3:// values from bibo:uri (Moby game pages use this property)."""
    term = "bibo:uri"
    rows = item_body.get(term) or []
    kept = [dict(row) for row in rows if not is_wasabi_s3_uri(str(row.get("@id") or ""))]
    if len(kept) == len(rows):
        return None
    return {term: kept}


def merge_staff_preservation_uri(
    item_body: dict,
    term: str,
    new_row: dict[str, Any],
    other_rows: list[dict[str, Any]] | None = None,
) -> dict[str, list]:
    """Keep non-s3 relation/URI values; store one staff s3:// row per bag on the item.

    `other_rows` are the URIs of the item's other bags (other ledger rows on the same item).
    Any other s3:// value is stale and is dropped.
    """
    rows = [dict(row) for row in (item_body.get(term) or [])]
    rows = [row for row in rows if not is_wasabi_s3_uri(str(row.get("@id") or ""))]
    seen: set[str] = set()
    for row in [*(other_rows or []), new_row]:
        uri = str(row.get("@id") or "")
        if uri and uri not in seen:
            seen.add(uri)
            rows.append(row)
    return {term: rows}


def _patch_item_aip_uri(
    session: requests.Session,
    base: str,
    creds: dict,
    item_id: int,
    *,
    aip_uri: str,
    uri_property: str,
    uri_is_public: bool,
    api,
    other_uris: list[str] | None = None,
) -> bool:
    get_url = api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(get_url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}")
    item_body = resp.json()
    pid = api.resolve_property_id(session, base, creds, uri_property)
    row = uri_value_row(pid, aip_uri, is_public=uri_is_public)
    others = [uri_value_row(pid, u, is_public=uri_is_public) for u in sorted(set(other_uris or [])) if u != aip_uri]
    bibo_fix = filter_bibo_uri_public(item_body)
    s3_rows = [
        row
        for row in (item_body.get(uri_property) or [])
        if is_wasabi_s3_uri(str(row.get("@id") or ""))
    ]
    wanted = {aip_uri, *(r["@id"] for r in others)}
    relation_ok = (
        len(s3_rows) == len(wanted)
        and {str(r.get("@id") or "") for r in s3_rows} == wanted
        and all(bool(r.get("is_public")) == uri_is_public for r in s3_rows)
    )
    if relation_ok and not bibo_fix:
        return False
    updates: dict[str, list] = merge_staff_preservation_uri(item_body, uri_property, row, others)
    if bibo_fix:
        updates = {**updates, **bibo_fix}
    api.patch_item_rdf_values(session, base, creds, item_id, updates, item_body=item_body)
    return True


def _load_yaml(path: Path) -> dict:
    if yaml is None:
        raise RuntimeError("PyYAML required")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_omeka_catalog_config(config_root: Path) -> dict:
    """Omeka REST registration settings from omeka-catalog.yaml."""
    path = config_root / "omeka-catalog.yaml"
    if path.is_file():
        return _load_yaml(path)
    raise FileNotFoundError(f"Missing omeka-catalog.yaml under {config_root}")


def require_omeka_api_config(catalog_cfg: dict) -> dict:
    from config_require import require_bool, require_dict, require_str

    api = require_dict(catalog_cfg, "api", where="omeka-catalog.yaml")
    template = api.get("resource_template_label")
    if template is not None and not isinstance(template, str):
        raise ValueError("omeka-catalog.yaml api.resource_template_label must be a string")
    return {
        # Template for new press items; unset = none (dumps take theirs from dump_catalog).
        "resource_template_label": (template or "").strip() or None,
        "base_url": require_str(api, "base_url", where="omeka-catalog.yaml api"),
        "credentials_file": require_str(api, "credentials_file", where="omeka-catalog.yaml api"),
        "site_slug": require_str(api, "site_slug", where="omeka-catalog.yaml api"),
        "default_is_public": require_bool(api, "default_is_public", where="omeka-catalog.yaml api"),
        "item_set_title": require_str(api, "item_set_title", where="omeka-catalog.yaml api"),
    }


def require_external_dip_config(catalog_cfg: dict) -> dict:
    from config_require import require_dict, require_str

    dip = require_dict(catalog_cfg, "external_dip", where="omeka-catalog.yaml")
    return {
        "dip_storage": require_str(dip, "dip_storage", where="omeka-catalog.yaml external_dip"),
        "dip_ingester": require_str(dip, "dip_ingester", where="omeka-catalog.yaml external_dip"),
    }


def apply_staff_aip_uri_after_register(aip_cfg: dict) -> bool:
    from config_require import require_bool

    return require_bool(aip_cfg, "apply_uri_after_register", where="omeka-catalog.yaml aip_wasabi")


def ledger_aip_wasabi_prefix(db_cfg: dict, game_key: str) -> str | None:
    if psycopg is None:
        raise RuntimeError("psycopg required")
    conn = psycopg.connect(
        host=db_cfg["host"],
        port=int(db_cfg.get("port", 5432)),
        dbname=db_cfg["database"],
        user=db_cfg["user"],
        password=db_cfg["password"],
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT aip_wasabi_prefix FROM game_ingest WHERE game_key = %s",
                (game_key,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        return None
    return str(row[0]).strip()


def ledger_preservation_package_s3_uri(
    db_cfg: dict, game_key: str, wasabi: dict
) -> str | None:
    """BagIt s3:// URI from ledger (package_storage_prefix or legacy keys)."""
    if psycopg is None:
        raise RuntimeError("psycopg required")
    conn = psycopg.connect(
        host=db_cfg["host"],
        port=int(db_cfg.get("port", 5432)),
        dbname=db_cfg["database"],
        user=db_cfg["user"],
        password=db_cfg["password"],
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT package_storage_prefix, aip_wasabi_prefix, ingest_kind
                FROM game_ingest WHERE game_key = %s
                """,
                (game_key,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return _s3_uri_from_ledger_row(row, wasabi)


def ledger_other_bag_s3_uris(db_cfg: dict, item_id: int, game_key: str, wasabi: dict) -> list[str]:
    """s3:// URIs of the item's other bags: complete ledger rows on the same Omeka item."""
    if psycopg is None:
        raise RuntimeError("psycopg required")
    with psycopg.connect(
        host=db_cfg["host"],
        port=int(db_cfg.get("port", 5432)),
        dbname=db_cfg["database"],
        user=db_cfg["user"],
        password=db_cfg["password"],
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT package_storage_prefix, aip_wasabi_prefix, ingest_kind
                FROM game_ingest
                WHERE omeka_item_id = %s AND game_key <> %s AND status = 'complete'
                """,
                (item_id, game_key),
            )
            rows = cur.fetchall()
    return sorted({u for u in (_s3_uri_from_ledger_row(r, wasabi) for r in rows) if u})


def _s3_uri_from_ledger_row(row, wasabi: dict) -> str | None:
    """(package_storage_prefix, aip_wasabi_prefix, ingest_kind) -> the bag's s3:// URI."""
    from preservation_common import wasabi_bucket_for_storage_prefix

    storage_prefix, aip_prefix, ingest_kind = row[0], row[1], row[2]
    kind = str(ingest_kind or "").strip() or None
    if storage_prefix:
        raw = str(storage_prefix).strip()
        if raw.startswith("s3://"):
            return raw.rstrip("/") + "/"
        bucket = wasabi_bucket_for_storage_prefix(wasabi, raw, ingest_kind=kind)
        return aip_s3_uri(bucket=bucket, storage_prefix=raw)
    if aip_prefix:
        prefix = aip_prefix
        raw = str(prefix).strip()
        if raw.startswith("s3://"):
            return raw.rstrip("/")
        bucket = wasabi_bucket_for_storage_prefix(wasabi, raw, ingest_kind=kind)
        return aip_s3_uri(bucket=bucket, storage_prefix=raw)
    return None


def strip_wasabi_s3_from_relation(
    session: requests.Session,
    base: str,
    creds: dict,
    item_id: int,
    *,
    relation_term: str = "dcterms:relation",
    api: type[OmekaItemApi],
) -> bool:
    """Remove all s3:// values from relation (e.g. duplicate staff URIs shown when logged in)."""
    get_url = api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(get_url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}")
    item_body = resp.json()
    rows = item_body.get(relation_term) or []
    kept = [dict(row) for row in rows if not is_wasabi_s3_uri(str(row.get("@id") or ""))]
    if len(kept) == len(rows):
        return False
    api.patch_item_rdf_values(
        session, base, creds, item_id, {relation_term: kept}, item_body=item_body
    )
    return True


def strip_public_wasabi_bibo_uri(
    session: requests.Session,
    base: str,
    creds: dict,
    item_id: int,
    *,
    api: type[OmekaItemApi],
) -> bool:
    """Remove s3:// from bibo:uri so anonymous users never see storage locations."""
    get_url = api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(get_url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}")
    item_body = resp.json()
    bibo_fix = filter_bibo_uri_public(item_body)
    if not bibo_fix:
        return False
    api.patch_item_rdf_values(session, base, creds, item_id, bibo_fix, item_body=item_body)
    return True


def apply_item_aip_uri(
    session: requests.Session,
    base: str,
    creds: dict,
    game_key: str,
    item_id: int,
    *,
    ingest_cfg: dict,
    config_root: Path,
    api: type[OmekaItemApi],
) -> str | None:
    """Apply configured staff-only s3:// AIP URI from the ledger onto an Omeka item."""
    catalog_cfg = load_omeka_catalog_config(config_root)
    aip_cfg = catalog_cfg.get("aip_wasabi") or {}
    if not apply_staff_aip_uri_after_register(aip_cfg):
        return None
    wasabi = ingest_cfg.get("wasabi") or {}
    if not isinstance(wasabi.get("buckets"), dict) or not wasabi.get("buckets"):
        return None
    db_cfg = _load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    uri = ledger_preservation_package_s3_uri(db_cfg, game_key, wasabi)
    if not uri:
        return None
    from config_require import require_bool, require_str

    term = require_str(aip_cfg, "uri_property", where="omeka-catalog.yaml aip_wasabi")
    is_public = require_bool(aip_cfg, "uri_is_public", where="omeka-catalog.yaml aip_wasabi")
    _patch_item_aip_uri(
        session,
        base,
        creds,
        item_id,
        aip_uri=uri,
        uri_property=term,
        uri_is_public=is_public,
        api=api,
        other_uris=ledger_other_bag_s3_uris(db_cfg, item_id, game_key, wasabi),
    )
    return uri
