"""Detect Omeka S DIP package media (not stray image/file attachments)."""
from __future__ import annotations

from typing import Any, Callable


def media_is_disc_contents(media_body: dict[str, Any]) -> bool:
    """The disc contents package of a data-disc dump (build_disc_contents_bag.py), a second
    omeka_dip_package media on the item: never the item's own package."""
    data = media_body.get("data") if isinstance(media_body.get("data"), dict) else {}
    return str(data.get("package_storage_prefix") or "").strip().lstrip("/").startswith("disc-contents/")


def media_is_dip_package(media_body: dict[str, Any], *, dip_ingester: str) -> bool:
    """True when media is omeka_dip_package or Wasabi S3 BagIt DIP (not a disc contents package)."""
    if media_is_disc_contents(media_body):
        return False
    renderer = str(media_body.get("o:renderer") or media_body.get("o:ingester") or "").strip()
    if renderer == dip_ingester:
        return True
    data = media_body.get("data") if isinstance(media_body.get("data"), dict) else {}
    if str(data.get("package_storage_prefix") or "").strip() and data.get("dip_storage") == "wasabi-s3":
        return True
    if str(data.get("dip_wasabi_uri") or "").startswith("s3://") and renderer == dip_ingester:
        return True
    return False


def _norm_prefix(value: Any) -> str:
    return str(value or "").strip().strip("/")


def media_package_prefix(media_body: dict[str, Any]) -> str:
    data = media_body.get("data") if isinstance(media_body.get("data"), dict) else {}
    return _norm_prefix(data.get("package_storage_prefix"))


Others = tuple[set[int], set[str]]
NO_OTHERS: Others = (set(), set())


def other_bags_on_item(conn, item_id: int, game_key: str) -> Others:
    """Media ids and storage prefixes of the other complete or quarantined ledger rows on this item.

    An item can hold several bags (press kits from more than one folder), one ledger row each.
    A quarantined row still owns its package media (hidden, not deleted), so a new bag can
    join the item beside it.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT omeka_media_id, package_storage_prefix FROM game_ingest
            WHERE omeka_item_id = %s AND game_key <> %s AND status IN ('complete', 'quarantine')
            """,
            (item_id, game_key),
        )
        rows = cur.fetchall()
    return ({int(r[0]) for r in rows if r[0]}, {_norm_prefix(r[1]) for r in rows if r[1]})


def package_is_owned(media_body: dict[str, Any], others: Others) -> bool:
    """True when another ledger row owns this package media (by media id or storage prefix)."""
    media_ids, prefixes = others
    prefix = media_package_prefix(media_body)
    return int(media_body["o:id"]) in media_ids or bool(prefix and prefix in prefixes)


def pick_dip_media_id(
    media_bodies: list[dict[str, Any]],
    *,
    dip_ingester: str,
    ledger_media_id: int | None = None,
    package_storage_prefix: str | None = None,
    others: Others = NO_OTHERS,
    legacy_single: bool = True,
) -> int | None:
    """The DIP package media on an item that belongs to one bag, or None if it has none yet.

    Matches the ledger's media id first, then the bag's storage prefix. With `legacy_single`,
    an item with exactly one package that no other ledger row owns counts as this bag's
    (older local DIPs, or a bag re-uploaded under a new prefix).
    """
    pkgs = [b for b in media_bodies if media_is_dip_package(b, dip_ingester=dip_ingester)]
    ids = [int(b["o:id"]) for b in pkgs]
    if ledger_media_id is not None and int(ledger_media_id) in ids:
        return int(ledger_media_id)
    want = _norm_prefix(package_storage_prefix)
    if want:
        for body in pkgs:
            if media_package_prefix(body) == want:
                return int(body["o:id"])
    if legacy_single and len(pkgs) == 1 and not package_is_owned(pkgs[0], others):
        return ids[0]
    return None


def item_media_bodies(
    session: Any,
    base: str,
    creds: dict,
    item_id: int,
    *,
    api_url: Callable[[str, str, dict], str],
) -> list[dict[str, Any]] | None:
    """Every readable media body on the item, in item order; None when the item can't be read."""
    resp = session.get(api_url(base, f"items/{item_id}", creds), headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        return None
    out = []
    for ref in resp.json().get("o:media") or []:
        mid = ref.get("o:id")
        if mid is None:
            continue
        mresp = session.get(
            api_url(base, f"media/{int(mid)}", creds), headers={"Accept": "application/ld+json"}, timeout=120
        )
        if mresp.ok:
            out.append(mresp.json())
    return out


def find_dip_media_id_on_item(
    session: Any,
    base: str,
    creds: dict,
    item_id: int,
    dip_ingester: str,
    *,
    api_url: Callable[[str, str, dict], str],
    ledger_media_id: int | None = None,
    package_storage_prefix: str | None = None,
    others: Others | None = None,
) -> int | None:
    """A DIP package media on the item.

    Without bag details it returns the first package, which answers "has the item a package?".
    Pass the ledger row's media id, its storage prefix and `others` (other_bags_on_item) to get
    this bag's own package on an item that may hold several.
    """
    bodies = item_media_bodies(session, base, creds, item_id, api_url=api_url)
    if bodies is None:
        return None
    if ledger_media_id is None and not package_storage_prefix and others is None:
        for body in bodies:
            if media_is_dip_package(body, dip_ingester=dip_ingester):
                return int(body["o:id"])
        return None
    return pick_dip_media_id(
        bodies,
        dip_ingester=dip_ingester,
        ledger_media_id=ledger_media_id,
        package_storage_prefix=package_storage_prefix,
        others=others or NO_OTHERS,
    )
