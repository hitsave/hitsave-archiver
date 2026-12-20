"""Review queue: hidden Omeka items, the queue order, and the one-package-at-a-time page."""
from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))

from omeka_status import fetch_private_item_ids  # noqa: E402
from review_queue import (  # noqa: E402
    HiddenItems,
    next_in_queue,
    parse_item,
    parse_queue_args,
    queue_counts,
    row_to_review,
    render_review_empty,
    render_review_page,
    render_review_loading,
    render_review_unavailable,
)

ADMIN = "https://archive.hitsave.org/admin"
SITE = "https://archive.hitsave.org"


# --- fetch_private_item_ids -------------------------------------------------------------------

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


def test_private_ids_pages_until_empty(tmp_path) -> None:
    pages = {1: [{"o:id": 1}, {"o:id": 2}], 2: [{"o:id": 3}], 3: []}
    seen = []

    def get(url, params=None, **kw):
        seen.append(params)
        return _Resp(200, pages[params["page"]])

    assert fetch_private_item_ids(get=get, config_root=_config(tmp_path), per_page=2) == {1, 2, 3}
    assert seen[0]["is_public"] == "0" and seen[0]["key_identity"] == "id"


def test_private_ids_none_on_error(tmp_path) -> None:
    root = _config(tmp_path)
    assert fetch_private_item_ids(get=lambda u, **k: _Resp(500, {}), config_root=root) is None
    assert fetch_private_item_ids(get=lambda u, **k: _Resp(200, {"x": 1}), config_root=root) is None


# --- HiddenItems ------------------------------------------------------------------------------

class _Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_hidden_items_caches_refreshes_and_keeps_last_good() -> None:
    clock = _Clock()
    results = [{1, 2}, None, {3}]
    calls = []

    def fetch():
        calls.append(1)
        return results[len(calls) - 1]

    hidden = HiddenItems(fetch, ttl=600, clock=clock)
    assert hidden.ids() == {1, 2}
    clock.t = 100
    assert hidden.ids() == {1, 2} and len(calls) == 1  # cached
    hidden.mark_public(1)
    assert hidden.ids() == {2}
    hidden.mark_private(9)
    assert hidden.ids() == {2, 9}
    clock.t = 700
    assert hidden.ids() == {2, 9} and len(calls) == 2  # refresh failed: keep last good
    clock.t = 1400
    assert hidden.ids() == {3}


def test_hidden_items_none_when_never_loaded() -> None:
    assert HiddenItems(lambda: None).ids() is None


def test_hidden_items_warm_loads_in_the_background_and_requests_do_not_wait() -> None:
    started = []
    calls = []

    def fetch():
        calls.append(1)
        return {5}

    hidden = HiddenItems(fetch, spawn=started.append)
    hidden.warm()
    assert len(started) == 1 and calls == []  # handed to a thread, not run inline
    assert hidden.loading
    assert hidden.ids() is None and calls == []  # a request during the first load doesn't fetch again
    hidden.warm()
    assert len(started) == 1  # no second load while one runs
    started[0]()
    assert not hidden.loading
    assert hidden.ids() == {5} and len(calls) == 1


def test_hidden_items_refresher_reloads_on_each_tick_and_survives_errors() -> None:
    results = iter([{1}, RuntimeError("omeka down"), {2}])
    calls = []

    def fetch():
        calls.append(1)
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r

    hidden = HiddenItems(fetch)
    sleeps = []
    hidden.run_refresher(300, sleep=sleeps.append, should_stop=lambda: len(sleeps) >= 3)
    assert sleeps == [300, 300, 300]  # sleeps first: warm() does the first load
    assert len(calls) == 3
    assert hidden.ids() == {2}  # the error in between didn't stop the loop


def test_hidden_items_refresh_now_skips_while_a_load_runs() -> None:
    started = []
    calls = []
    hidden = HiddenItems(lambda: calls.append(1) or {1}, spawn=started.append)
    hidden.warm()
    hidden.refresh_now()
    assert calls == []  # the warm-up load is still pending, so no second fetch
    started[0]()
    hidden.refresh_now()
    assert len(calls) == 2


def test_hidden_items_failed_fetch_does_not_block_later_refreshes() -> None:
    def boom():
        raise RuntimeError("omeka down")

    hidden = HiddenItems(boom)
    try:
        hidden.refresh_now()
    except RuntimeError:
        pass
    assert not hidden.loading  # _refreshing was reset, so the next tick can try again


def test_hidden_items_failed_warm_is_not_loading() -> None:
    hidden = HiddenItems(lambda: None)
    hidden.warm()
    assert not hidden.loading


# --- queries ----------------------------------------------------------------------------------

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


def test_queue_counts_by_moby_status() -> None:
    conn = _Conn(lambda sql, args: ([("ok", 3), ("no_match", 2), (None, 1)], [("m",), ("n",)]))
    counts = queue_counts(lambda: conn, {1, 2})
    assert counts == {"ok": 3, "no_match": 2, "(none)": 1, "": 6}
    sql, args = conn.queries[0]
    assert "status IN ('complete', 'quarantine')" in sql and "omeka_item_id = ANY(%s)" in sql
    assert "HAVING bool_or(f.status = 'complete')" in sql  # a record with no complete bag isn't queued
    assert "min(f.id)" in sql  # an item with several bags counts once
    # A subquery tied to the outer row scans the whole table once per record (16 s a page in production).
    assert "game_ingest.omeka_item_id" not in sql
    assert sorted(args[0]) == [1, 2]


def test_next_in_queue_filters_and_wraps() -> None:
    def answer(sql, args):
        after = args[-1]
        rows = [(5, "k5", 105)] if after < 5 else []
        return rows, [("id",), ("game_key",), ("omeka_item_id",)]

    conn = _Conn(answer)
    assert next_in_queue(lambda: conn, {105}, moby="ok", after=0) == {"id": 5, "game_key": "k5", "omeka_item_id": 105}
    sql, args = conn.queries[0]
    assert "moby_status = %s" in sql and args[1] == "ok"
    conn.queries.clear()
    assert next_in_queue(lambda: conn, {105}, after=5)["id"] == 5  # wrapped to the start
    assert [a[-1] for _, a in conn.queries] == [5, 0]
    assert next_in_queue(lambda: conn, set(), after=0) is None


def _queue_answer(records):
    """Answer the queue's SQL from `records`: {row id: (omeka item id, moby_status)}, all complete."""
    def answer(sql, args):
        args = list(args)
        hidden = args.pop(0)
        rows = [(rid, item, moby) for rid, (item, moby) in sorted(records.items()) if item in hidden]
        if "omeka_item_id = %s" in sql:
            item_id = args.pop(0)
            rows = [r for r in rows if r[1] == item_id]
        if "moby_status = %s" in sql:
            moby = args.pop(0)
            rows = [r for r in rows if r[2] == moby]
        if "id > %s" in sql:
            after = args.pop(0)
            rows = [r for r in rows if r[0] > after]
        return rows[:1], [("id",), ("omeka_item_id",), ("moby_status",)]

    return answer


def test_return_link_shows_the_corrected_record_after_it_left_the_ambiguous_view() -> None:
    # Record 12 was ambiguous; the correction made it "ok". 20 is the next ambiguous record.
    conn = _Conn(_queue_answer({12: (345, "ok"), 20: (400, "ambiguous")}))
    row = row_to_review(lambda: conn, {345, 400}, moby="ambiguous", after=11, item=345)
    assert row["id"] == 12


def test_return_link_moves_on_when_the_record_left_the_queue() -> None:
    conn = _Conn(_queue_answer({12: (345, "ok"), 20: (400, "ambiguous")}))
    # Published: no longer hidden.
    assert row_to_review(lambda: conn, {400}, moby="ambiguous", after=11, item=345)["id"] == 20
    # Quarantined: still hidden, but it has no complete bag.
    conn = _Conn(_queue_answer({20: (400, "ambiguous")}))
    assert row_to_review(lambda: conn, {345, 400}, moby="ambiguous", after=11, item=345)["id"] == 20


def test_queue_without_an_item_keeps_its_filter() -> None:
    conn = _Conn(_queue_answer({12: (345, "ok"), 20: (400, "ambiguous")}))
    assert row_to_review(lambda: conn, {345, 400}, moby="ambiguous", after=11, item=0)["id"] == 20


def test_returned_record_still_continues_through_the_same_view() -> None:
    page = _page(moby="ambiguous")  # ROW has moby_status "ok"
    assert 'href="/review?moby=ambiguous&amp;after=12"' in page  # skip: next ambiguous, not this item again
    assert 'name="moby" value="ambiguous"' in page


def test_parse_item() -> None:
    assert parse_item({"item": ["345"]}) == 345
    assert parse_item({"item": ["x"]}) == parse_item({"item": ["-3"]}) == parse_item({}) == 0


def test_parse_queue_args() -> None:
    assert parse_queue_args({"moby": ["ok"], "after": ["12"]}) == ("ok", 12)
    assert parse_queue_args({"moby": ["bogus"], "after": ["x"]}) == ("", 0)
    assert parse_queue_args({}) == ("", 0)


# --- render -----------------------------------------------------------------------------------

ROW = {"id": 12, "game_key": "press-foo bar", "omeka_item_id": 345, "moby_status": "ok", "moby_title": "Foo <Bar>",
       "status": "complete", "updated_at": None}
ITEM = {
    "o:title": "Foo <Bar>",
    "dcterms:title": [{"@value": "Foo <Bar>"}],
    "dcterms:description": [{"@value": "Line one.\nLine two."}],
    "dcterms:creator": [{"@value": "Dev A"}],
    "bibo:uri": [{"@id": "https://www.mobygames.com/game/1/foo/"}],
}
COUNTS = {"ok": 3, "ambiguous": 1, "": 4}


def _page(**over):
    kw = dict(row=ROW, item=ITEM, counts=COUNTS, moby="ok", status_config={}, admin_base=ADMIN, site_base=SITE)
    kw.update(over)
    return render_review_page(**kw).decode()


def test_review_page_shows_record_and_escapes() -> None:
    page = _page()
    assert "Foo &lt;Bar&gt;" in page and "<Bar>" not in page
    assert "Line one.\nLine two." in page
    assert "Dev A" in page
    assert "https://www.mobygames.com/game/1/foo/" in page
    assert f"{ADMIN}/item/345/show" in page
    assert "/item?key=press-foo+bar" in page
    assert "3 left" in page


def test_review_page_actions() -> None:
    page = _page()
    assert 'action="/review/publish"' in page
    assert 'name="omeka_ref" value="345"' in page and 'name="after" value="12"' in page and 'name="moby" value="ok"' in page
    assert "Publish and next" in page and "data-busy" in page
    assert 'href="/review?moby=ok&amp;after=12"' in page  # skip
    from urllib.parse import urlencode

    query = urlencode({"omeka_ref": "345", "return_to": "/review?moby=ok&after=11&item=345"})  # comes back to this item
    assert html.escape(f"/correct?{query}") in page
    assert html.escape(f"/quarantine?{query}") in page


def test_review_page_moby_chips_link_and_highlight() -> None:
    page = _page(moby="ambiguous")
    assert 'href="/review?moby=ok"' in page and 'href="/review"' in page
    assert 'class="chip chip-active" href="/review?moby=ambiguous"' in page


def test_review_page_without_omeka_item_still_renders() -> None:
    page = _page(item=None)
    assert "couldn't read" in html.unescape(page).lower()
    assert "Publish and next" in page


def test_empty_and_unavailable_pages() -> None:
    assert "Nothing left to review" in render_review_empty(counts={"": 0}, moby="", status_config={}).decode()
    page = html.unescape(render_review_unavailable(status_config={}).decode())
    assert "Couldn't get the list of hidden items from Omeka" in page
    assert "still loading the list of hidden items" in render_review_loading(status_config={}).decode()


def test_review_page_warns_about_damaged_files_before_publishing() -> None:
    row = dict(ROW, inventory_json={"files": [
        {"path": "data/Foo/shot.jpg", "size_bytes": 9,
         "integrity": {"status": "damaged", "check": "pillow", "detail": "not a readable image (unknown or corrupt header)"}},
    ]})
    page = html.unescape(_page(row=row))
    assert "Damaged files (1)" in page and "shot.jpg" in page
    assert "Not a readable file of this type" in page
    assert "once this record is published" in page
    assert page.index("Damaged files (1)") < page.index("Publish and next")


def test_review_page_has_no_damaged_notice_without_damaged_files() -> None:
    assert "Damaged files" not in _page()


def test_review_page_links_the_public_item_page_first() -> None:
    page = _page()
    public = 'href="https://archive.hitsave.org/ark:/78322/345"'
    assert public in page and "Public page" in page
    assert page.index(public) < page.index(f'href="{ADMIN}/item/345/show"')


def test_review_page_links_the_public_page_even_without_omeka_details() -> None:
    assert 'href="https://archive.hitsave.org/ark:/78322/345"' in _page(item=None)


# --- "Use the MobyGames title" ----------------------------------------------------------------

def _title_form(page: str) -> dict[str, list[str]] | None:
    """Fields of the review page's MobyGames-title form, as a browser would post them."""
    import re

    m = re.search(r'<form method="post" action="/correct" class="moby-title-form">(.*?)</form>', page, re.S)
    if m is None:
        return None
    form: dict[str, list[str]] = {}
    for name, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', m.group(1)):
        form.setdefault(name, []).append(html.unescape(value))
    step = re.search(r'<button type="submit" name="step" value="([^"]+)"', m.group(1))
    if step:
        form["step"] = [step.group(1)]
    return form


def test_review_page_offers_the_moby_title_when_it_differs() -> None:
    page = _page(row=dict(ROW, moby_title="Foo & Bar: The Game"))
    assert "Foo &amp; Bar: The Game" in page
    assert "Change title to MobyGames title" in page
    form = _title_form(page)
    assert form is not None
    assert form["step"] == ["review"]
    assert form["omeka_ref"] == ["345"]
    assert form["title"] == ["Foo & Bar: The Game"] and form["orig_title"] == ["Foo <Bar>"]
    assert form["description"] == form["orig_description"] == ["Line one.\nLine two."]
    assert form["developer"] == form["orig_developer"] == ["Dev A"]
    assert form["moby_url"] == form["orig_moby_url"] == ["https://www.mobygames.com/game/1/foo/"]
    assert form["return_to"] == ["/review?moby=ok&after=11&item=345"]  # back to this record afterwards


def test_review_page_title_form_opens_a_check_with_only_the_title_changed() -> None:
    from catalog_correct import correct_post

    form = _title_form(_page(row=dict(ROW, moby_title="Foo & Bar: The Game")))
    runs: list[dict] = []
    page = correct_post(
        form,
        fetch_item=lambda item_id: ITEM,
        hint_for=lambda ref: None,
        run=lambda args: runs.append(args) or (0, ""),
        audit=lambda ref: None,
        status_config={},
    ).decode()
    assert "Check the changes" in page and not runs
    rows = page.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    assert rows.count("<tr>") == 1 and "Title" in rows
    assert "Foo &amp; Bar: The Game" in rows


def test_review_page_hides_the_moby_title_button_when_titles_match() -> None:
    page = _page(row=dict(ROW, moby_title="  Foo <Bar> "))
    assert _title_form(page) is None and "Change title to MobyGames title" not in page


def test_review_page_hides_the_moby_title_button_without_a_match() -> None:
    for status in ("ambiguous", "no_match", "error", None):
        assert _title_form(_page(row=dict(ROW, moby_status=status, moby_title="Other"))) is None
    assert _title_form(_page(row=dict(ROW, moby_title=None))) is None
    assert _title_form(_page(row=dict(ROW, moby_title="Other"), item=None)) is None


def test_review_page_offers_the_moby_title_for_incomplete_matches() -> None:
    assert _title_form(_page(row=dict(ROW, moby_status="incomplete", moby_title="Other"))) is not None


def test_review_page_names_quarantined_packages_that_publishing_leaves_out() -> None:
    bad = {"game_key": "press-foo-old", "source_path": "/x/Foo_Concept", "block_reason": "not_press_material"}
    page = _page(row=dict(ROW, status="quarantine"), quarantined=[bad])
    assert "1 quarantined package" in page and "Publishing leaves it out." in page
    assert "/item?key=press-foo-old" in page and "not_press_material" in page
    assert "Publish and next" in page


def test_review_page_without_quarantined_packages_has_no_package_note() -> None:
    assert "quarantined package" not in _page()
