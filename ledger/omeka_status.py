"""Read-only Omeka lookups: the item JSON (correction form) and whether it is public (item page)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import yaml

TIMEOUT_S = 5


def _default_config_root() -> Path:
    return Path(os.environ.get("HITSAVE_CONFIG_ROOT", "/config"))


def _api_settings(config_root: Path) -> tuple[str, dict]:
    """(api base url, credentials), resolved like scripts/set-omeka-visibility.py."""
    api_cfg = yaml.safe_load((config_root / "omeka-catalog.yaml").read_text())["api"]
    cred_path = config_root / api_cfg["credentials_file"]
    rel = Path(api_cfg["credentials_file"])
    if rel.parts and rel.parts[0] == "config":
        cred_path = config_root / Path(*rel.parts[1:])
    creds = yaml.safe_load(cred_path.read_text())
    return str(api_cfg["base_url"]).rstrip("/"), creds


def fetch_item_json(
    item_id: int,
    *,
    get: Callable | None = None,
    config_root: Path | None = None,
) -> dict | None:
    """The Omeka item's JSON, or None when it can't be read (no config, Omeka down, not found, …)."""
    try:
        base, creds = _api_settings(config_root or _default_config_root())
        query = urlencode({"key_identity": creds["key_identity"], "key_credential": creds["key_credential"]})
        if get is None:
            import requests

            get = requests.get
        resp = get(f"{base}/items/{int(item_id)}?{query}", headers={"Accept": "application/json"}, timeout=TIMEOUT_S)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001 - callers render a page whatever goes wrong here
        return None


def fetch_item_is_public(
    item_id: int,
    *,
    get: Callable | None = None,
    config_root: Path | None = None,
) -> bool | None:
    """o:is_public of the Omeka item, or None when it can't be read."""
    data = fetch_item_json(item_id, get=get, config_root=config_root)
    value = data.get("o:is_public") if data else None
    return value if isinstance(value, bool) else None


def fetch_private_item_ids(
    *,
    get: Callable | None = None,
    config_root: Path | None = None,
    per_page: int = 1000,
    max_pages: int = 50,
) -> set[int] | None:
    """Ids of every hidden (o:is_public = false) Omeka item, or None when Omeka can't be read."""
    return _fetch_private_ids("items", {}, get=get, config_root=config_root, per_page=per_page, max_pages=max_pages)


def fetch_private_package_media_ids(
    *,
    get: Callable | None = None,
    config_root: Path | None = None,
    per_page: int = 1000,
    max_pages: int = 50,
) -> set[int] | None:
    """Ids of every hidden bag package media (renderer omeka_dip_package), or None when Omeka
    can't be read. A hidden package on a public item is a new bag held for review."""
    return _fetch_private_ids(
        "media", {"renderer": "omeka_dip_package"},
        get=get, config_root=config_root, per_page=per_page, max_pages=max_pages,
    )


def _fetch_private_ids(
    resource: str,
    extra: dict,
    *,
    get: Callable | None,
    config_root: Path | None,
    per_page: int,
    max_pages: int,
) -> set[int] | None:
    try:
        base, creds = _api_settings(config_root or _default_config_root())
        if get is None:
            import requests

            get = requests.get
        ids: set[int] = set()
        for page in range(1, max_pages + 1):
            params = {
                "key_identity": creds["key_identity"],
                "key_credential": creds["key_credential"],
                "is_public": "0",
                "per_page": per_page,
                "page": page,
                **extra,
            }
            resp = get(f"{base}/{resource}", params=params, headers={"Accept": "application/json"}, timeout=60)
            if resp.status_code != 200:
                return None
            data = resp.json()
            if not isinstance(data, list):
                return None
            if not data:
                break
            ids.update(int(i["o:id"]) for i in data if isinstance(i, dict) and "o:id" in i)
        return ids
    except Exception:  # noqa: BLE001 - callers show "couldn't read Omeka" instead
        return None
