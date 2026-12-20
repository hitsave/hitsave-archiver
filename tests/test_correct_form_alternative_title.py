"""Alternative titles on the ledger's correction form and in the Windmill job it submits."""
from __future__ import annotations

import subprocess
from pathlib import Path

from test_catalog_correct_web import ITEM, Fakes, _get, _hidden, _post
from test_ledger_correct_review import CURRENT

from correct_review import Change, old_title_to_keep, plan_changes, side_effects, windmill_args

JOB = Path(__file__).resolve().parents[1] / "windmill_ops/wmill/f/hitsave/correct_catalog_item.sh"


def test_one_per_line_and_commas_are_kept() -> None:
    same = dict(CURRENT, alternative_title=" Foo, Bar \r\n\r\nFB\r\n")
    assert plan_changes(CURRENT, same, clear_moby=False)[0] == []
    changes, errors = plan_changes(CURRENT, dict(CURRENT, alternative_title="Foo, Bar\r\nFB\r\nNew"), clear_moby=False)
    assert errors == [] and changes == [Change("alternative_title", "Foo, Bar\nFB", "Foo, Bar\nFB\nNew", "set")]
    kw = {"clear_moby": False, "former_title": "", "correction_summary": "", "execute": True}
    assert windmill_args("1", changes, **kw) == {"omeka_ref": "1", "alternative_title": "Foo, Bar\nFB\nNew"}
    cleared, _ = plan_changes(CURRENT, dict(CURRENT, alternative_title=""), clear_moby=False)
    assert windmill_args("1", cleared, **kw) == {"omeka_ref": "1", "clear_alternative_title": True}
    assert side_effects(changes, clear_moby=False, execute=True) == []


def test_old_title_to_keep() -> None:
    title = [Change("title", "Blockd", "Block'd", "set")]
    assert old_title_to_keep(title, "") == "Blockd"
    assert old_title_to_keep(title, "Other\r\nblockd") == ""  # already kept
    assert old_title_to_keep([Change("title", "foo", "Foo", "set")], "") == ""  # only the case changed
    assert old_title_to_keep([Change("title", "", "Foo", "set")], "") == ""
    assert old_title_to_keep([Change("publisher", "a", "b", "set")], "") == ""


def test_review_offers_to_keep_the_old_title() -> None:
    fakes = Fakes(dict(ITEM, **{"dcterms:alternative": [{"@value": "Foo, Too"}]}))
    form = _hidden(_get({"omeka_ref": ["42"]}, fakes))
    assert form["alternative_title"] == ["Foo, Too"]
    form["title"] = ["Foo Deluxe"]
    review = _post(form, "review", fakes)
    assert 'value="keep_title"' in review and "<Bar>" not in review
    kept = _post(_hidden(review), "keep_title", fakes)
    assert "Check the changes" in kept and 'value="keep_title"' not in kept
    assert fakes.runs == []
    _post(_hidden(kept), "apply", fakes)
    assert fakes.runs == [{"omeka_ref": "42", "title": "Foo Deluxe", "alternative_title": "Foo, Too\nFoo <Bar>"}]


def test_no_offer_without_a_title_change() -> None:
    fakes = Fakes()
    form = _hidden(_get({"omeka_ref": ["42"]}, fakes))
    form["alternative_title"] = ["Other"]
    assert 'value="keep_title"' not in _post(form, "review", fakes)


def _job_args(tmp_path: Path, alternative_title: str = "", clear: str = "false") -> list[str]:
    """The alternative-title arguments the job passes to correct-catalog-item.py."""
    stub = tmp_path / "bootstrap.sh"
    stub.write_text("archiver_compose() { printf '%s\\0' \"$@\"; }\n")
    job = tmp_path / "job.sh"
    job.write_text(JOB.read_text().replace("/run/hitsave/hitsave-bootstrap.sh", str(stub)))
    earlier = ["42", "", "", "false", "", "", "false", "", "false", "true", "", "", "true", "", "false"]
    out = subprocess.run(["bash", "-euo", "pipefail", str(job), *earlier, alternative_title, clear],
                         capture_output=True, text=True, check=True).stdout
    assert out.startswith("run\0")
    return [a for a in out.split("\0") if "alternative" in a]


def test_windmill_job_passes_each_line_as_one_title(tmp_path) -> None:
    assert _job_args(tmp_path, "Foo, Bar\n\n-dash") == ["--alternative-title=Foo, Bar", "--alternative-title=-dash"]
    assert _job_args(tmp_path) == []
    assert _job_args(tmp_path, clear="true") == ["--clear-alternative-title"]
