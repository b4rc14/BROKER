"""Tests de la lista de seguimiento."""

from pathlib import Path

import pytest

from broker.data.watchlist import DEFAULT_WATCHLIST, load_watchlist


def test_ignores_comments_blank_lines_and_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "watchlist.txt"
    path.write_text("# Mis acciones\nnvda\n\nAAPL  # Apple\nNVDA\n", encoding="utf-8")
    assert load_watchlist(path) == ["NVDA", "AAPL"]


def test_empty_watchlist_raises(tmp_path: Path) -> None:
    path = tmp_path / "watchlist.txt"
    path.write_text("# solo comentarios\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_watchlist(path)


def test_project_watchlist_loads() -> None:
    assert load_watchlist(DEFAULT_WATCHLIST)
