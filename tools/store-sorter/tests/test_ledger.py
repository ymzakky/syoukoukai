"""追跡台帳（CSV）のテスト。

face-picker 側の tests/test_ledger.py と対になる。片方を直したら
もう片方も見直すこと（ledger.py 自体が意図的な重複実装のため）。
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from store_sorter import ledger

BOM = b"\xef\xbb\xbf"


def _row(**kwargs) -> dict:
    base = dict(
        batch_id="20260726-120000",
        original_name="からあげ専門店コッコ_02.jpg",
        original_path="からあげ専門店コッコ_02.jpg",
        extracted_name="からあげ専門店コッコ",
        master_name="からあげ専門店コッコ",
        match_score=1.0,
        match_status="確定済み",
        resolved_name="からあげ専門店コッコ",
        folder_name="からあげ専門店コッコ",
        final_name="からあげ専門店コッコ_02.jpg",
        result="moved",
    )
    base.update(kwargs)
    return ledger.build_row(**base)


def test_new_file_has_bom_and_header(tmp_path: Path) -> None:
    """新規作成時は BOM 付きでヘッダが 1 行だけ書かれる。"""
    ledger.append_rows(tmp_path, [_row()])

    path = ledger.ledger_path(tmp_path)
    raw = path.read_bytes()
    assert raw.startswith(BOM), "Excel が Shift_JIS と誤認しないよう BOM が要る"

    text = raw.decode("utf-8-sig")
    lines = [l for l in text.splitlines() if l]
    assert len(lines) == 2  # ヘッダ + 1 行
    assert lines[0].split(",")[0] == "timestamp"


def test_append_does_not_duplicate_bom_or_header(tmp_path: Path) -> None:
    """2 回目以降の追記で BOM とヘッダが重複しない。"""
    ledger.append_rows(tmp_path, [_row()])
    ledger.append_rows(tmp_path, [_row(), _row()])

    path = ledger.ledger_path(tmp_path)
    raw = path.read_bytes()

    assert raw.count(BOM) == 1, "BOM は先頭に 1 つだけ"

    text = raw.decode("utf-8-sig")
    assert "﻿" not in text, "行の途中に BOM が紛れ込んではいけない"

    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 3
    # ヘッダ行がデータとして混ざっていないこと
    assert all(r["timestamp"] != "timestamp" for r in rows)


def test_read_rows_roundtrip_japanese(tmp_path: Path) -> None:
    """日本語・カンマ・改行を含む値が壊れずに読み戻せる。"""
    ledger.append_rows(
        tmp_path,
        [
            _row(
                original_name="から,あげ_01.jpg",
                error="失敗しました\n二行目",
                folder_name="から,あげ",
            )
        ],
    )
    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["original_name"] == "から,あげ_01.jpg"
    assert rows[0]["error"] == "失敗しました\n二行目"
    assert rows[0]["folder_name"] == "から,あげ"


def test_no_bare_cr_in_output(tmp_path: Path) -> None:
    """newline="" が効いていて \\r\\r\\n にならない。"""
    ledger.append_rows(tmp_path, [_row()])
    raw = ledger.ledger_path(tmp_path).read_bytes()
    assert b"\r\r\n" not in raw


def test_renamed_on_collision_flag() -> None:
    """衝突連番で名前が変わった行を機械的に検出できる。"""
    same = _row(final_name="写真.jpg", original_name="写真.jpg")
    assert same["renamed_on_collision"] == "FALSE"

    renamed = _row(final_name="写真_1.jpg", original_name="写真.jpg")
    assert renamed["renamed_on_collision"] == "TRUE"


def test_empty_rows_does_not_create_file(tmp_path: Path) -> None:
    """書く行が無ければファイルを作らない（空の台帳を散らかさない）。"""
    ledger.append_rows(tmp_path, [])
    assert not ledger.ledger_path(tmp_path).exists()


def test_read_rows_missing_file(tmp_path: Path) -> None:
    """台帳が無い場合は空リスト（例外にしない）。"""
    assert ledger.read_rows(tmp_path) == []


def test_falls_back_when_locked(tmp_path: Path, monkeypatch) -> None:
    """台帳がロックされている場合は別名で残す（記録を失わない）。

    Excel で台帳を開いたまま実行すると Windows が排他ロックするため、
    現場で確実に起きる。
    """
    path = ledger.ledger_path(tmp_path)
    real_open = Path.open

    def fake_open(self, *args, **kwargs):
        if self == path:
            raise PermissionError("locked by Excel")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fake_open)

    written = ledger.append_rows(tmp_path, [_row()], batch_id="20260726-120000")

    assert written != path
    assert written.exists()
    assert "20260726-120000" in written.name
    assert written.read_bytes().startswith(BOM)


def test_extra_keys_are_ignored(tmp_path: Path) -> None:
    """未知のキーが混ざっても落ちない（extrasaction="ignore"）。"""
    row = _row()
    row["未知の列"] = "x"
    ledger.append_rows(tmp_path, [row])
    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 1
    assert "未知の列" not in rows[0]


def test_columns_order_is_stable() -> None:
    """列順は CSV の互換性そのもの。変わったら過去の台帳と食い違う。"""
    assert ledger.COLUMNS[0] == "timestamp"
    assert "original_name" in ledger.COLUMNS
    assert "folder_name" in ledger.COLUMNS
    # 結合キーと原本名は必須
    assert ledger.COLUMNS.index("original_name") < ledger.COLUMNS.index("result")
