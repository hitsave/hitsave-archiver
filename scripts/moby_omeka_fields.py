#!/usr/bin/env python3
"""Map ledger Moby metadata to Omeka API property payloads (shared by upload + apply)."""
from __future__ import annotations

import re
from typing import Any, Callable

from moby_resolve import (
    moby_attribution_for_omeka_rights,
    moby_description_for_omeka,
    normalize_moby_omeka_profile,
    uses_moby_catalog_data,
)
from omeka_staff_metadata import is_wasabi_s3_uri
from press_material_description import press_material_description
from rights_access import merged_rights


def public_bibo_uri_rows_without_moby(item_body: dict | None) -> list[dict]:
    """Keep non-Wasabi bibo:uri values except MobyGames catalog pages."""
    rows: list[dict] = []
    seen: set[str] = set()
    if not item_body:
        return rows
    for row in item_body.get("bibo:uri") or []:
        uri = str(row.get("@id") or "").strip()
        if not uri or is_wasabi_s3_uri(uri):
            continue
        if "mobygames.com" in uri.casefold():
            continue
        if uri in seen:
            continue
        seen.add(uri)
        rows.append(dict(row))
    return rows


_URL = re.compile(r"https?://\S+", re.IGNORECASE)


def parse_moby_links(text: str) -> list[tuple[str, str]]:
    """MobyGames links typed one per line, each optionally labelled: "Wii: https://…" or a bare URL.

    A record holding several versions of a game (Wii, PSP, DS) can link each version's MobyGames
    page. Returns (label, url) pairs in the order typed, without repeated URLs; label is "" when the
    line has none. Raises ValueError for a line with no URL or a URL outside mobygames.com.
    """
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in (text or "").replace("\r", "\n").split("\n"):
        if not line.strip():
            continue
        match = _URL.search(line)
        if match is None:
            raise ValueError(f"no URL on the MobyGames line {line.strip()!r}")
        url = match.group(0).rstrip(".,;)")
        if "mobygames.com" not in url.casefold():
            raise ValueError(f"not a MobyGames URL: {url!r}")
        label = " ".join(line[: match.start()].split()).rstrip(":|-–— ").strip()
        if url not in seen:
            seen.add(url)
            links.append((label, url))
    return links


def _game_page(url: str) -> str:
    return url.strip().casefold().split("://", 1)[-1].removeprefix("www.").rstrip("/")


def has_moby_link(item_body: dict | None, moby_url: str) -> bool:
    """True when the item already links *moby_url* among its MobyGames pages."""
    want = _game_page(moby_url)
    return any(
        _game_page(str(row.get("@id") or "")) == want
        for row in (item_body or {}).get("bibo:uri") or []
        if "mobygames.com" in str(row.get("@id") or "").casefold()
    )


def moby_bibo_uri_rows(
    item_body: dict | None,
    moby_url: str,
    property_id: int,
    uri_value: Callable[[int, str], dict],
) -> list[dict]:
    """Public Moby game pages in bibo:uri (never mix with Wasabi s3:// storage URIs).

    *moby_url* holds one link per line (parse_moby_links). They replace every MobyGames URL already
    on the item. A labelled link gets the label as its o:label, which Omeka shows as the link text.
    """
    rows = public_bibo_uri_rows_without_moby(item_body)
    try:
        links = parse_moby_links(moby_url)
    except ValueError:  # ingest passes the ledger's one URL as it is; only corrections check lines
        links = [("", moby_url.strip())] if moby_url.strip() else []
    for label, url in links:
        row = uri_value(property_id, url)
        row.setdefault("is_public", True)
        if label:
            row["o:label"] = label
        rows.append(row)
    return rows


def append_moby_fields_to_payload(
    payload: dict[str, list],
    metadata_json: dict,
    moby_cfg: dict,
    *,
    session: Any,
    base: str,
    creds: dict,
    literal_value: Callable[[int, str], dict],
    uri_value: Callable[[int, str], dict],
    resolve_property_id: Callable[..., int],
    game_title: str | None = None,
    inventory_json: dict | None = None,
    item_body: dict | None = None,
    omeka_profile: str = "press_material",
) -> None:
    if not uses_moby_catalog_data(metadata_json):
        return
    profile = normalize_moby_omeka_profile(omeka_profile)
    if profile == "none":
        return
    credit = moby_attribution_for_omeka_rights(
        metadata_json, moby_cfg, omeka_profile=profile
    )
    rights_pid = resolve_property_id(session, base, creds, "dcterms:rights")
    # The credit replaces the old credit, never the item's RightsStatements.org value.
    payload["dcterms:rights"] = merged_rights(item_body, [literal_value(rights_pid, credit)], rights_pid)
    title = (game_title or metadata_json.get("moby_title") or metadata_json.get("search_title") or "").strip()
    if profile == "game_catalog":
        desc = moby_description_for_omeka(metadata_json, moby_cfg)
    else:
        desc = press_material_description(title, inventory_json)
    payload["dcterms:description"] = [
        literal_value(resolve_property_id(session, base, creds, "dcterms:description"), desc)
    ]
    moby_url = metadata_json.get("moby_url")
    if not moby_url and metadata_json.get("moby_game_id"):
        from moby_resolve import moby_public_game_url

        moby_url = moby_public_game_url(moby_cfg, metadata_json["moby_game_id"])
    if moby_url and not has_moby_link(item_body, str(moby_url)):
        # A record whose MobyGames links already include this game keeps them all: staff may have
        # linked each version of the game (Wii, PSP, DS), and the ledger knows only the first.
        bibo_pid = resolve_property_id(session, base, creds, "bibo:uri")
        rows = moby_bibo_uri_rows(item_body, str(moby_url), bibo_pid, uri_value)
        if rows:
            payload["bibo:uri"] = rows
    if profile == "game_catalog":
        release = metadata_json.get("first_release_date")
        if release:
            payload["dcterms:date"] = [
                literal_value(resolve_property_id(session, base, creds, "dcterms:date"), release)
            ]
    else:
        # Omeka PATCH merges existing RDF values; clear stale Moby release dates explicitly.
        payload["dcterms:date"] = []
    publishers = metadata_json.get("publishers") or []
    if publishers:
        publisher_pid = resolve_property_id(session, base, creds, "dcterms:publisher")
        payload["dcterms:publisher"] = [literal_value(publisher_pid, name) for name in publishers]
    developers = metadata_json.get("developers") or []
    if developers:
        creator_pid = resolve_property_id(session, base, creds, "dcterms:creator")
        payload["dcterms:creator"] = [literal_value(creator_pid, name) for name in developers]
