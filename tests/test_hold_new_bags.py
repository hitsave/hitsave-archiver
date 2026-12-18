"""New bags on public items are held for review: attached private, listed in Review > New
packages, published or rejected one bag at a time without touching the item."""
from __future__ import annotations

import datetime as dt
import html
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "ledger"))

import pytest  # noqa: E402

from omeka_attach_existing import new_bag_is_public  # noqa: E402
from omeka_status import fetch_private_package_media_ids  # noqa: E402
from package_review import (  # noqa: E402
    held_count,
    next_held,
    parse_after,
    render_package_review_empty,
    render_package_review_page,
    render_package_review_unavailable,
    tab_links,
)

ADMIN = "https://archive.hitsave.org/admin"
SITE = "https://archive.hitsave.org"
NO_OTHERS = (set(), set())


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- attach ------------------------------------------------------------------------------------

def test_new_bag_on_public_item_with_a_bag_is_held_private() -> None:
    assert new_bag_is_public(True, ({701}, {"press-material/a/x"})) is False
    assert new_bag_is_public(True, (set(), {"press-material/a/x"})) is False


def test_first_bag_and_private_items_keep_the_items_visibility() -> None:
    assert new_bag_is_public(True, NO_OTHERS) is True
    assert new_bag_is_public(False, NO_OTHERS) is False
    assert new_bag_is_public(False, ({701}, set())) is False


# --- set-omeka-visibility --game-key -----------------------------------------------------------

def test_visibility_for_one_bag_touches_only_its_media() -> None:
    vis = _script("set-omeka-visibility")
    rows = [("first-01", 701), ("current-01", 905)]
    assert vis.bag_resources(rows, "current-01") == [("media", 905)]
    with pytest.raises(SystemExit):
        vis.bag_resources(rows, "other-item-bag")
    with pytest.raises(SystemExit):
        vis.bag_resources([("no-media", None)], "no-media")


# --- curation-quarantine --game-key ------------------------------------------------------------

def test_rejecting_one_bag_keeps_an_item_that_has_other_bags() -> None:
    q = _script("curation-quarantine-omeka")
    rows = [("current-01", 700, 905)]
    assert q.omeka_ids_to_hide(rows, keep_items=frozenset({700})) == [("media", 905)]
    # The item's last bag: the item is hidden too, as before.
    assert q.omeka_ids_to_hide(rows) == [("items", 700), ("media", 905)]


# --- hidden package media ------------------------------------------------------------------------

class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


def _config(tmp_path: Path) -> Path:
    (tmp_path / "secrets").mkdir()
    (tmp_path / "omeka-catalog.yaml").write_text(
        "api:\n  base_url: http://omeka/api\n  credentials_file: config/secrets/omeka.yaml\n"
    )
    (tmp_path / "secrets" / "omeka.yaml").write_text("key_identity: id\nkey_credential: cred\n")
    return tmp_path


def test_private_package_media_lists_only_hidden_packages(tmp_path) -> None:
    seen = []

    def get(url, params=None, **kw):
        seen.append((url, params))
        return _Resp(200, [{"o:id": 905}] if params["page"] == 1 else [])

    assert fetch_private_package_media_ids(get=get, config_root=_config(tmp_path)) == {905}
    url, params = seen[0]
    assert url.endswith("/media") and params["is_public"] == "0" and params["renderer"] == "omeka_dip_package"


# --- queue queries -------------------------------------------------------------------------------

class _Cur:
    def __init__(self, conn):
        self.conn = conn
        self.description = None
        self._rows = []

    def execute(self, sql, args):
        self.conn.queries.append((sql, args))
        self._rows, self.description = self.conn.answer(sql, args)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def __init__(self, answer):
        self.answer = answer
        self.queries = []

    def cursor(self):
        return _Cur(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_held_bags_are_private_packages_on_public_items_with_another_bag() -> None:
    conn = _Conn(lambda sql, args: ([(2,)], [("count",)]))
    assert held_count(lambda: conn, {100}, {905, 906}) == 2
    sql, args = conn.queries[0]
    assert "omeka_media_id = ANY(%s)" in sql and "NOT (omeka_item_id = ANY(%s))" in sql
    assert "HAVING count(*) > 1" in sql  # an item's only bag is reviewed with the item
    assert "min(f.id)" not in sql  # the oldest bag counts too: it may come back from quarantine
    assert args == ([905, 906], [100])
    assert held_count(lambda: conn, {100}, set()) == 0


def test_next_held_wraps_round() -> None:
    def answer(sql, args):
        return ([(7, "k7", 700, 905)] if args[-1] < 7 else []), [("id",), ("game_key",), ("omeka_item_id",), ("omeka_media_id",)]

    conn = _Conn(answer)
    assert next_held(lambda: conn, set(), {905}, after=7)["id"] == 7
    assert [a[-1] for _, a in conn.queries] == [7, 0]
    assert next_held(lambda: conn, set(), set()) is None


def test_parse_after() -> None:
    assert parse_after({"after": ["12"]}) == 12
    assert parse_after({"after": ["x"]}) == 0
    assert parse_after({}) == 0


# --- page ------------------------------------------------------------------------------------------

ROW = {
    "id": 47114,
    "game_key": "a-hat-in-time-01a2370d",
    "omeka_item_id": 26749,
    "omeka_media_id": 44841,
    "source_path": "Current/GamespJP/A Hat in Time",
    "file_count": 10,
    "total_bytes": 18_000_000,
    "created_at": dt.datetime(2026, 12, 2, 13, 58),
}
OTHER = {
    "game_key": "a-hat-in-time-01a151ce",
    "source_path": "Representation_Copies/A/A_Hat_In_Time",
    "file_count": 4,
    "total_bytes": 4_500_000,
    "created_at": dt.datetime(2026, 10, 19),
}


def _page(item=None, others=(OTHER,)) -> str:
    return render_package_review_page(
        row=ROW, item=item if item is not None else {"o:title": "A Hat <In> Time"}, others=list(others), left=3,
        status_config={}, admin_base=ADMIN, site_base=SITE,
    ).decode()


def test_page_shows_the_new_package_beside_the_published_ones() -> None:
    page = _page()
    assert html.escape("A Hat <In> Time") in page and "<In>" not in page
    assert "A Hat in Time</a> · added 2 Dec 2026 · 10 files · 18.0 MB" in page
    assert "A_Hat_In_Time</a> · added 19 Oct 2026 · 4 files · 4.5 MB" in page
    assert f"{ADMIN}/media/44841/show" in page
    assert "3 left" in page


def test_page_actions_publish_skip_and_reject_one_package() -> None:
    page = _page()
    assert 'action="/review/packages/publish"' in page and 'action="/review/packages/reject"' in page
    assert 'name="game_key" value="a-hat-in-time-01a2370d"' in page
    assert 'name="note" required' in page
    assert 'href="/review/packages?after=47114"' in page  # skip
    # Correcting the record comes back to this same package (the queue resumes after id - 1).
    assert 'href="/correct?omeka_ref=' in page
    assert "return_to=%2Freview%2Fpackages%3Fafter%3D47113" in html.unescape(page)


def test_tabs_link_both_queues() -> None:
    tabs = tab_links(4, active="packages")
    assert 'href="/review"' in tabs and "New packages (4)" in tabs
    assert 'chip chip-active" href="/review/packages"' in tabs
    assert "New packages</a>" in tab_links(None, active="records")


def test_empty_and_unavailable_pages() -> None:
    assert "No new packages waiting" in render_package_review_empty(status_config={}).decode()
    assert "still loading" in render_package_review_unavailable(loading=True, status_config={}).decode()
    assert "Couldn" in render_package_review_unavailable(loading=False, status_config={}).decode()


# --- post-register check ---------------------------------------------------------------------------

class _Session:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def get(self, url, **kw):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


class _ItemResp:
    def __init__(self, ok, media_ids=()):
        self.ok = ok
        self._media = [{"o:id": m} for m in media_ids]

    def json(self):
        return {"o:media": self._media}


def _url(base, path, creds):
    return f"{base}/{path}"


def test_package_check_retries_a_failed_read() -> None:
    from omeka_attach_existing import package_on_item

    s = _Session([_ItemResp(False), ConnectionError("blip"), _ItemResp(True, [28059, 44869])])
    assert package_on_item(s, "b", {}, 28058, 44869, api_url=_url, sleep=lambda _: None) is True
    assert s.calls == 3


def test_package_check_fails_when_the_package_never_shows() -> None:
    from omeka_attach_existing import package_on_item

    s = _Session([_ItemResp(True, [28059])] * 3)
    assert package_on_item(s, "b", {}, 28058, 44869, api_url=_url, sleep=lambda _: None) is False


# --- review cards: every package, damaged files from every package -------------------------------

DAMAGED = {"files": [
    {"path": "data/A Hat in Time/shot.jpg", "size_bytes": 9,
     "integrity": {"status": "damaged", "check": "pillow", "detail": "not a readable image (unknown or corrupt header)"}},
]}


def _records_page(bags):
    from review_queue import render_review_page

    row = {"id": 1063, "game_key": "a-hat-in-time-01a151ce", "omeka_item_id": 26749, "moby_status": "ok",
           "moby_title": "A Hat in Time", "status": "complete"}
    return html.unescape(render_review_page(
        row=row, item={"o:title": "A Hat in Time"}, counts={"": 1}, moby="", status_config={},
        admin_base=ADMIN, site_base=SITE, bags=bags,
    ).decode())


def test_records_card_lists_every_package_and_their_damaged_files() -> None:
    first = dict(OTHER, id=1063, inventory_json={"files": []})
    newer = dict(ROW, inventory_json=DAMAGED)
    page = _records_page([first, newer])
    assert "<strong>2 packages</strong> on this record. Publishing makes all of them public." in page
    assert "A_Hat_In_Time</a> · added 19 Oct 2026" in page and "A Hat in Time</a> · added 2 Dec 2026" in page
    # The damaged file is in the newer bag, not the one the queue row points at.
    assert "Damaged files (1)" in page and "shot.jpg" in page
    assert "<th scope=\"col\">Package</th>" in page and "<td>A Hat in Time</td>" in page


def test_records_card_with_one_package_looks_as_before() -> None:
    page = _records_page([dict(OTHER, id=1063, inventory_json=DAMAGED)])
    assert "packages on this record" not in page
    assert "Damaged files (1)" in page and "<th scope=\"col\">Package</th>" not in page


def test_package_card_shows_the_new_packages_damaged_files() -> None:
    page = html.unescape(render_package_review_page(
        row=dict(ROW, inventory_json=DAMAGED), item={"o:title": "A Hat in Time"}, others=[OTHER], left=1,
        status_config={}, admin_base=ADMIN, site_base=SITE,
    ).decode())
    assert "Damaged files (1)" in page and page.index("Damaged files (1)") < page.index("Publish package and next")


def test_public_damaged_page_leaves_out_held_packages() -> None:
    dfp = _script("publish-damaged-files-page")
    rows = [
        {"game_key": "first", "omeka_item_id": 26749, "omeka_media_id": 26750, "inventory_json": DAMAGED},
        {"game_key": "held", "omeka_item_id": 26749, "omeka_media_id": 44841, "inventory_json": DAMAGED},
    ]
    items = dfp.damaged_entries(rows, item_title=lambda i: "A Hat in Time", media_public=lambda m: m == 26750)
    assert len(items) == 1 and items[0]["item_id"] == 26749
