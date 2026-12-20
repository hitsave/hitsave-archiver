"""correct-catalog-item.py: alternative titles (dcterms:alternative)."""
from __future__ import annotations

import pytest
from test_correct_catalog_item_donor import _main, omeka  # noqa: F401 - omeka is a fixture


def _titles(*names):
    return {"dcterms:alternative": [{"property_id": 1, "@value": n} for n in names]}


def test_alternative_title_is_the_only_field_changed(omeka, monkeypatch, capsys) -> None:  # noqa: F811
    _main(monkeypatch, "--omeka-ref", "28298", "--alternative-title", " Blockd ")
    assert omeka["updates"] == _titles("Blockd")
    assert "title and MobyGames link unchanged" in capsys.readouterr().out


def test_repeat_for_several_and_keep_commas(omeka, monkeypatch) -> None:  # noqa: F811
    _main(monkeypatch, "--omeka-ref", "1", "--alternative-title", "Me, Myself", "--alternative-title", "B")
    assert omeka["updates"] == _titles("Me, Myself", "B")


def test_clear_alternative_title(omeka, monkeypatch) -> None:  # noqa: F811
    _main(monkeypatch, "--omeka-ref", "1", "--clear-alternative-title")
    assert omeka["updates"] == {"dcterms:alternative": []}


def test_set_and_clear_together_is_refused(omeka, monkeypatch) -> None:  # noqa: F811
    with pytest.raises(SystemExit, match="not both"):
        _main(monkeypatch, "--omeka-ref", "1", "--alternative-title", "A", "--clear-alternative-title")


def test_blank_alternative_title_is_no_correction(omeka, monkeypatch) -> None:  # noqa: F811
    with pytest.raises(SystemExit, match="at least one correction field"):
        _main(monkeypatch, "--omeka-ref", "1", "--alternative-title", " ")
