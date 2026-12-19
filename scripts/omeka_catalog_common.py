"""Shared Omeka catalog registration helpers."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import requests

_SCRIPTS = Path(__file__).resolve().parent


def load_register_dip_omeka_api() -> Any:
    path = _SCRIPTS / "register-dip-omeka-api.py"
    spec = importlib.util.spec_from_file_location("register_dip_omeka_api", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def set_resource_public(
    session: requests.Session,
    base: str,
    creds: dict,
    resource: str,
    resource_id: int,
    *,
    is_public: bool,
    api: Any,
) -> None:
    url = api.api_url(base, f"{resource}/{resource_id}", creds)
    resp = session.patch(
        url,
        headers={"Accept": "application/ld+json", "Content-Type": "application/json"},
        json={"o:is_public": is_public},
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(
            f"PATCH {resource} {resource_id} visibility failed ({resp.status_code}): {resp.text[:800]}"
        )


def ensure_item_set(
    session: requests.Session,
    base: str,
    creds: dict,
    title: str,
    *,
    is_public: bool,
    api: Any,
    sync_visibility_on_existing: bool = False,
) -> int:
    try:
        item_set_id = api.resolve_item_set_id(session, base, creds, title)
    except RuntimeError:
        url = api.api_url(base, "item_sets", creds)
        payload = {"o:title": title, "o:is_public": is_public}
        resp = session.post(
            url,
            json=payload,
            headers={"Accept": "application/ld+json"},
            timeout=120,
        )
        if not resp.ok:
            raise RuntimeError(f"Create item set failed ({resp.status_code}): {resp.text[:800]}")
        item_set_id = int(resp.json()["o:id"])
    else:
        if sync_visibility_on_existing:
            set_resource_public(
                session, base, creds, "item_sets", item_set_id, is_public=is_public, api=api
            )
    return item_set_id


def resolve_dump_item_set_id(
    session: requests.Session,
    base: str,
    creds: dict,
    dump_cfg: dict,
    *,
    is_public: bool,
    api: Any,
) -> int:
    configured_id = dump_cfg.get("item_set_id")
    if configured_id is not None:
        return int(configured_id)
    return ensure_item_set(
        session,
        base,
        creds,
        str(dump_cfg["item_set_title"]),
        is_public=is_public,
        api=api,
        sync_visibility_on_existing=True,
    )


def apply_item_item_sets(
    session: requests.Session,
    base: str,
    creds: dict,
    item_id: int,
    item_set_ids: list[int],
    *,
    api: Any,
) -> None:
    """Put item_set_ids first, keeping every other set the item already has (full-item PUT).

    Registration owns its configured set(s); sets an admin added by hand (e.g. Famitsu Wave on
    Famitsu Wave DVDs, next to the automated Coverdiscs set) must survive a re-register.
    Re-running with a different configured set leaves the old one in place: remove it by hand.
    """
    get_url = api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(get_url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(
            f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}"
        )
    item_body = resp.json()
    put_body = {k: v for k, v in item_body.items() if not str(k).startswith("@")}
    existing = [int(s["o:id"]) for s in item_body.get("o:item_set") or [] if s.get("o:id") is not None]
    ordered = list(item_set_ids)
    for sid in existing:
        if sid not in ordered:
            ordered.append(sid)
    put_body["o:item_set"] = [{"o:id": sid} for sid in ordered]
    put_url = api.api_url(base, f"items/{item_id}", creds)
    put = session.put(
        put_url,
        headers={"Accept": "application/ld+json", "Content-Type": "application/json"},
        json=put_body,
        timeout=120,
    )
    if not put.ok:
        raise RuntimeError(
            f"PUT item {item_id} item sets failed ({put.status_code}): {put.text[:800]}"
        )


def resolve_resource_template(
    session: requests.Session,
    base: str,
    creds: dict,
    label: str,
    *,
    api: Any,
) -> tuple[int, int | None]:
    url = api.api_url(base, "resource_templates", creds)
    resp = session.get(
        url,
        params={"label": label},
        headers={"Accept": "application/ld+json"},
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(
            f"List resource templates failed ({resp.status_code}): {resp.text[:800]}"
        )
    rows = resp.json()
    if not rows:
        raise RuntimeError(f"Resource template not found: {label!r}")
    row = rows[0]
    template_id = int(row["o:id"])
    rc = row.get("o:resource_class") or {}
    class_id = rc.get("o:id")
    return template_id, int(class_id) if class_id is not None else None


def apply_item_resource_template(
    session: requests.Session,
    base: str,
    creds: dict,
    item_id: int,
    template_id: int,
    *,
    resource_class_id: int | None = None,
    only_if_unset: bool = False,
    api: Any,
) -> bool:
    """Set the item's resource template (and its class) with a full-item PUT.

    With only_if_unset, an item that already has a template keeps it: an admin may have picked
    another one by hand. Returns True when the item was changed.
    """
    url = api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(
            f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}"
        )
    item_body = resp.json()
    current = (item_body.get("o:resource_template") or {}).get("o:id")
    if only_if_unset and current is not None:
        return False
    current_class = (item_body.get("o:resource_class") or {}).get("o:id")
    if current == template_id and (resource_class_id is None or current_class == resource_class_id):
        return False
    put_body = {k: v for k, v in item_body.items() if not str(k).startswith("@")}
    put_body["o:resource_template"] = {"o:id": template_id}
    if resource_class_id is not None:
        put_body["o:resource_class"] = {"o:id": resource_class_id}
    put = session.put(
        url,
        headers={"Accept": "application/ld+json", "Content-Type": "application/json"},
        json=put_body,
        timeout=120,
    )
    if not put.ok:
        raise RuntimeError(
            f"PUT item {item_id} resource template failed ({put.status_code}): {put.text[:800]}"
        )
    return True
