"""Attach a new bag to an Omeka item that already exists (game YAML `attach_to_omeka_item`).

Used for press kits that were catalogued by hand before the bag pipeline, and for a second
folder of press material for a game that already has an item (it then holds several bags,
one ledger row each). The item keeps its title, description and other values. Registration
adds the bag as a DIP package media with the item's own visibility, then hides the item's
older flat file media (they stay on the item, private, so nothing is lost and they can be
shown again).
"""
from __future__ import annotations

import time
from typing import Any, Callable

from omeka_dip_media import Others, media_is_dip_package, package_is_owned, pick_dip_media_id

ApiUrl = Callable[[str, str, dict], str]
JSON_LD = {"Accept": "application/ld+json"}


def attach_item_id(game_cfg: dict) -> int | None:
    """The existing item id from game YAML, or None when the key is absent."""
    raw = game_cfg.get("attach_to_omeka_item")
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise SystemExit(f"attach_to_omeka_item must be an Omeka item id, got {raw!r}")
    try:
        item_id = int(raw)
    except (TypeError, ValueError):
        raise SystemExit(f"attach_to_omeka_item must be an Omeka item id, got {raw!r}") from None
    if item_id <= 0:
        raise SystemExit(f"attach_to_omeka_item must be a positive item id, got {raw!r}")
    return item_id


def get_item(session: Any, base: str, creds: dict, item_id: int, *, api_url: ApiUrl) -> dict:
    resp = session.get(api_url(base, f"items/{item_id}", creds), headers=JSON_LD, timeout=120)
    if not resp.ok:
        raise SystemExit(
            f"attach_to_omeka_item {item_id}: GET item failed ({resp.status_code}); "
            "check the id before rerunning"
        )
    return resp.json()


def item_media(session: Any, base: str, creds: dict, item_body: dict, *, api_url: ApiUrl) -> list[dict]:
    """Full media bodies for every media on the item, in item order."""
    out = []
    for ref in item_body.get("o:media") or []:
        mid = ref.get("o:id")
        if mid is None:
            continue
        resp = session.get(api_url(base, f"media/{int(mid)}", creds), headers=JSON_LD, timeout=120)
        if not resp.ok:
            raise RuntimeError(f"GET media {mid} failed ({resp.status_code}): {resp.text[:400]}")
        out.append(resp.json())
    return out


def our_package_id(
    media: list[dict],
    *,
    dip_ingester: str,
    ledger_media_id: int | None,
    package_storage_prefix: str,
    others: Others,
    item_id: int,
) -> int | None:
    """This bag's package media on the item (a rerun), or None when it still has to be added.

    An item can hold several bags: packages that other ledger rows own stay as they are. A
    package that no ledger row owns stops the run, rather than guessing whose it is.
    """
    mine = pick_dip_media_id(
        media,
        dip_ingester=dip_ingester,
        ledger_media_id=ledger_media_id,
        package_storage_prefix=package_storage_prefix,
        legacy_single=False,
    )
    if mine is not None:
        return mine
    unknown = [
        int(b["o:id"])
        for b in media
        if media_is_dip_package(b, dip_ingester=dip_ingester) and not package_is_owned(b, others)
    ]
    if unknown:
        raise SystemExit(
            f"Item {item_id} has a bag (media {', '.join(map(str, unknown))}) that no ledger row owns; "
            "not adding another until that is sorted out"
        )
    return None


def package_on_item(
    session: Any,
    base: str,
    creds: dict,
    item_id: int,
    media_id: int,
    *,
    api_url: ApiUrl,
    tries: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """True once the item lists this package media. Retries a failed or stale read, so a brief
    Omeka hiccup does not fail a registration that worked (item 28058, 2026-12-02)."""
    for attempt in range(tries):
        if attempt:
            sleep(3 * attempt)
        try:
            resp = session.get(api_url(base, f"items/{item_id}", creds), headers=JSON_LD, timeout=120)
        except Exception:  # noqa: BLE001 - network error: try again
            continue
        if resp.ok and any(int(m.get("o:id", 0)) == int(media_id) for m in resp.json().get("o:media") or []):
            return True
    return False


def new_bag_is_public(item_public: bool, others: Others) -> bool:
    """Visibility for a bag attached to an existing item.

    A bag on a private item stays private with it. A bag on a public item that already has
    another bag is held private until someone reviews it in the ledger (Review > New packages);
    publishing the item's first bag on its own would not need that, so it takes the item's
    visibility as before.
    """
    media_ids, prefixes = others
    return bool(item_public) and not (media_ids or prefixes)


def flat_media_to_hide(media: list[dict], *, keep_media_id: int, dip_ingester: str) -> list[dict]:
    """Public media other than the bag (and any other package media) — the old flat files."""
    return [
        body
        for body in media
        if int(body["o:id"]) != keep_media_id
        and not media_is_dip_package(body, dip_ingester=dip_ingester)
        and str(body.get("o:ingester") or "") != dip_ingester
        and body.get("o:is_public") is True
    ]


def hide_media(session: Any, base: str, creds: dict, media_id: int, *, api_url: ApiUrl) -> None:
    """Make one media private. A body with only `o:` keys leaves the media's values alone."""
    resp = session.patch(
        api_url(base, f"media/{media_id}", creds),
        json={"o:is_public": False},
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(f"PATCH media {media_id} failed ({resp.status_code}): {resp.text[:400]}")
