from pathlib import Path

from store_sorter import file_ops, ledger
from store_sorter.models import Candidate, MatchRow, Status


def test_sanitize_folder_name():
    assert file_ops.sanitize_folder_name("A/B:C") == "A_B_C"
    assert file_ops.sanitize_folder_name("  .店舗.  ") == "店舗"
    assert file_ops.sanitize_folder_name("") == "未分類"


def test_unique_destination(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    dest = file_ops.unique_destination(tmp_path, "a.jpg")
    assert dest.name == "a_1.jpg"


def _make_row(tmp_path, name, files):
    paths = []
    for f in files:
        p = tmp_path / f
        p.write_bytes(b"img")
        paths.append(p)
    return MatchRow(
        extracted_name=name, files=paths, status=Status.CONFIRMED, resolved_name=name
    )


def test_move_files(tmp_path):
    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg", "山田商店_2.jpg"])
    summary = file_ops.move_files([row], tmp_path)

    assert summary["moved"] == 2
    assert summary["failed"] == []
    dest_dir = tmp_path / "山田商店"
    assert dest_dir.is_dir()
    assert (dest_dir / "山田商店_1.jpg").exists()
    assert (dest_dir / "山田商店_2.jpg").exists()


def test_move_files_skips_excluded(tmp_path):
    row = _make_row(tmp_path, "除外店", ["除外店_1.jpg"])
    row.included = False
    summary = file_ops.move_files([row], tmp_path)
    assert summary["moved"] == 0
    assert not (tmp_path / "除外店").exists()


def test_move_files_name_collision(tmp_path):
    # 別々のサブフォルダにある同名ファイルが、同じフォルダ名に解決される場合は連番付与
    src_a = tmp_path / "a"
    src_b = tmp_path / "b"
    src_a.mkdir()
    src_b.mkdir()
    (src_a / "写真.jpg").write_bytes(b"img-a")
    (src_b / "写真.jpg").write_bytes(b"img-b")

    a = MatchRow(
        extracted_name="店A",
        files=[src_a / "写真.jpg"],
        status=Status.CONFIRMED,
        resolved_name="共通",
    )
    b = MatchRow(
        extracted_name="店B",
        files=[src_b / "写真.jpg"],
        status=Status.CONFIRMED,
        resolved_name="共通",
    )
    summary = file_ops.move_files([a, b], tmp_path)
    assert summary["moved"] == 2
    dest = tmp_path / "共通"
    assert (dest / "写真.jpg").exists()
    assert (dest / "写真_1.jpg").exists()


# ------------------------------------------------------------------
# 追跡台帳
# ------------------------------------------------------------------


def test_move_files_writes_ledger(tmp_path):
    """移動 1 件につき台帳に 1 行残る（元の名前と移動先が対応づく）。"""
    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg", "山田商店_2.jpg"])
    summary = file_ops.move_files([row], tmp_path)

    assert summary["logged"] == 2
    assert Path(summary["ledger_path"]).name == ledger.LEDGER_FILENAME

    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 2
    assert {r["original_name"] for r in rows} == {"山田商店_1.jpg", "山田商店_2.jpg"}
    assert all(r["folder_name"] == "山田商店" for r in rows)
    assert all(r["final_name"] == r["original_name"] for r in rows)
    assert all(r["result"] == "moved" for r in rows)
    assert all(r["renamed_on_collision"] == "FALSE" for r in rows)
    assert all(r["batch_id"] == summary["batch_id"] for r in rows)


def test_ledger_records_match_status(tmp_path):
    """曖昧・不明の行が台帳から絞り込める（人が判断した箇所＝疑わしい箇所）。"""
    row = _make_row(tmp_path, "やまだ商店", ["やまだ商店_1.jpg"])
    row.status = Status.AMBIGUOUS
    row.best_master = "山田商店"
    row.score = 0.82
    row.resolved_name = "山田商店"
    row.candidates = [Candidate(master_name="山田商店", score=0.82)]

    file_ops.move_files([row], tmp_path)

    r = ledger.read_rows(tmp_path)[0]
    assert r["match_status"] == "曖昧"
    assert r["extracted_name"] == "やまだ商店"
    assert r["master_name"] == "山田商店"
    assert r["resolved_name"] == "山田商店"
    assert r["folder_name"] == "山田商店"
    assert r["match_score"] == "0.820"


def test_ledger_flags_collision_rename(tmp_path):
    """衝突連番で名前が変わったことを台帳から検出できる。

    ファイル名だけを見ても「写真_1.jpg」が元々どの名前だったか分からないので、
    ここが唯一の手掛かりになる。
    """
    src_a = tmp_path / "a"
    src_b = tmp_path / "b"
    src_a.mkdir()
    src_b.mkdir()
    (src_a / "写真.jpg").write_bytes(b"img-a")
    (src_b / "写真.jpg").write_bytes(b"img-b")

    rows_in = [
        MatchRow(
            extracted_name=n,
            files=[p / "写真.jpg"],
            status=Status.CONFIRMED,
            resolved_name="共通",
        )
        for n, p in (("店A", src_a), ("店B", src_b))
    ]
    file_ops.move_files(rows_in, tmp_path)

    rows = ledger.read_rows(tmp_path)
    renamed = [r for r in rows if r["renamed_on_collision"] == "TRUE"]
    assert len(renamed) == 1
    assert renamed[0]["original_name"] == "写真.jpg"
    assert renamed[0]["final_name"] == "写真_1.jpg"


def test_ledger_excludes_unchecked_rows(tmp_path):
    """移動対象外の行は台帳にも載らない。"""
    row = _make_row(tmp_path, "除外店", ["除外店_1.jpg"])
    row.included = False
    file_ops.move_files([row], tmp_path)
    assert ledger.read_rows(tmp_path) == []


def test_ledger_records_skipped(tmp_path):
    """元ファイルが消えていた場合も記録する。"""
    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg"])
    row.files[0].unlink()

    summary = file_ops.move_files([row], tmp_path)
    assert summary["skipped"] == 1

    r = ledger.read_rows(tmp_path)[0]
    assert r["result"] == "skipped"
    assert r["original_name"] == "山田商店_1.jpg"


def test_ledger_appends_across_runs(tmp_path):
    """2 回実行すると追記され、ヘッダは 1 行のまま。"""
    file_ops.move_files([_make_row(tmp_path, "A店", ["A店_1.jpg"])], tmp_path)
    file_ops.move_files([_make_row(tmp_path, "B店", ["B店_1.jpg"])], tmp_path)

    rows = ledger.read_rows(tmp_path)
    assert len(rows) == 2
    assert {r["folder_name"] for r in rows} == {"A店", "B店"}
    assert len({r["batch_id"] for r in rows}) >= 1


def test_ledger_written_on_cancel(tmp_path):
    """キャンセルしても済んだ分は台帳に残る（try/finally）。"""

    class _Cancel:
        def __init__(self):
            self.calls = 0

        def is_set(self):
            self.calls += 1
            # 1 件目は通し、2 件目でキャンセル
            return self.calls > 1

    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg", "山田商店_2.jpg"])
    summary = file_ops.move_files([row], tmp_path, cancel_event=_Cancel())

    assert summary["cancelled"] is True
    assert summary["moved"] == 1
    assert len(ledger.read_rows(tmp_path)) == 1


def test_write_ledger_false_skips_file(tmp_path):
    """台帳を書かないモード（既存テスト・呼び出し側の隔離用）。"""
    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg"])
    summary = file_ops.move_files([row], tmp_path, write_ledger=False)

    assert summary["moved"] == 1
    assert summary["logged"] == 0
    assert not ledger.ledger_path(tmp_path).exists()


def test_ledger_failure_does_not_fail_move(tmp_path, monkeypatch):
    """台帳が書けなくても移動自体は成功として扱う。"""

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ledger, "append_rows", boom)

    row = _make_row(tmp_path, "山田商店", ["山田商店_1.jpg"])
    summary = file_ops.move_files([row], tmp_path)

    assert summary["moved"] == 1
    assert (tmp_path / "山田商店" / "山田商店_1.jpg").exists()
    assert any("台帳の記録に失敗" in e for _, e in summary["failed"])
