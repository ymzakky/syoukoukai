"""追跡台帳（CSV）のテスト。

store-sorter 側の tests/test_ledger.py と対になる。片方を直したら
もう片方も見直すこと（ledger.py 自体が意図的な重複実装のため）。
"""

from __future__ import annotations

from pathlib import Path

from face_picker import ledger

BOM = b"\xef\xbb\xbf"


def _row(**kwargs) -> dict:
    base = dict(
        batch_id="20260726-120000",
        event=ledger.EVENT_RENAME,
        folder_name="からあげ専門店コッコ",
        original_name="からあげ専門店コッコ_02.jpg",
        renamed_name="顔写真_からあげ専門店コッコ_02.jpg",
        embedded_stem="からあげ専門店コッコ_02",
        cropped=True,
    )
    base.update(kwargs)
    return ledger.build_row(**base)


def test_new_file_has_bom_and_header(tmp_path: Path) -> None:
    """新規作成時は BOM 付きでヘッダが 1 行だけ書かれる。"""
    ledger.append_rows(tmp_path, [_row()])

    path = ledger.ledger_path(tmp_path)
    raw = path.read_bytes()
    assert raw.startswith(BOM), "Excel が Shift_JIS と誤認しないよう BOM が要る"

    lines = [l for l in raw.decode("utf-8-sig").splitlines() if l]
    assert len(lines) == 2  # ヘッダ + 1 行
    assert lines[0].split(",")[0] == "timestamp"


def test_append_does_not_duplicate_bom_or_header(tmp_path: Path) -> None:
    """2 回目以降の追記で BOM とヘッダが重複しない。"""
    ledger.append_rows(tmp_path, [_row()])
    ledger.append_rows(tmp_path, [_row(), _row()])

    raw = ledger.ledger_path(tmp_path).read_bytes()
    assert raw.count(BOM) == 1, "BOM は先頭に 1 つだけ"
    assert "﻿" not in raw.decode("utf-8-sig"), "行の途中に BOM が紛れ込んではいけない"

    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 3
    assert all(r["timestamp"] != "timestamp" for r in rows)


def test_read_rows_roundtrip_japanese(tmp_path: Path) -> None:
    """日本語・カンマ・改行を含む値が壊れずに読み戻せる。"""
    ledger.append_rows(
        tmp_path,
        [_row(original_name="から,あげ_01.jpg", error="失敗\n二行目")],
    )
    rows = ledger.read_rows(tmp_path)
    assert rows[0]["original_name"] == "から,あげ_01.jpg"
    assert rows[0]["error"] == "失敗\n二行目"


def test_no_bare_cr_in_output(tmp_path: Path) -> None:
    """newline="" が効いていて \\r\\r\\n にならない。"""
    ledger.append_rows(tmp_path, [_row()])
    assert b"\r\r\n" not in ledger.ledger_path(tmp_path).read_bytes()


def test_truncated_flag() -> None:
    """切り詰めの有無を機械的に検出できる。"""
    assert _row(truncated=False)["truncated"] == "FALSE"
    assert _row(truncated=True)["truncated"] == "TRUE"


def test_events_are_distinguishable(tmp_path: Path) -> None:
    """rename / undo / collect が同じ台帳に区別して残る。"""
    ledger.append_rows(
        tmp_path,
        [
            _row(event=ledger.EVENT_RENAME),
            _row(event=ledger.EVENT_UNDO),
            _row(
                event=ledger.EVENT_COLLECT,
                collect_name="からあげ専門店コッコ.jpg",
                source_name="顔写真_からあげ専門店コッコ_02.jpg",
            ),
        ],
    )
    rows = ledger.read_rows(tmp_path)
    assert [r["event"] for r in rows] == ["rename", "undo", "collect"]
    assert rows[2]["collect_name"] == "からあげ専門店コッコ.jpg"


def test_empty_rows_does_not_create_file(tmp_path: Path) -> None:
    """書く行が無ければファイルを作らない。"""
    ledger.append_rows(tmp_path, [])
    assert not ledger.ledger_path(tmp_path).exists()


def test_read_rows_missing_file(tmp_path: Path) -> None:
    """台帳が無い場合は空リスト（例外にしない）。"""
    assert ledger.read_rows(tmp_path) == []


def test_falls_back_when_locked(tmp_path: Path, monkeypatch) -> None:
    """台帳がロックされている場合は別名で残す（記録を失わない）。"""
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
    """未知のキーが混ざっても落ちない。"""
    row = _row()
    row["未知の列"] = "x"
    ledger.append_rows(tmp_path, [row])
    assert "未知の列" not in ledger.read_rows(tmp_path)[0]
