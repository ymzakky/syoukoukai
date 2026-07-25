"""rename_ops のテスト（実ファイル操作・日本語フォルダ名）。

【ゲート】GUI なしで「正しくリネームでき、確実に元に戻せる」ことを
ここで保証する。GUI はこの薄いラッパーに徹する。
"""

from __future__ import annotations

import threading

from PIL import Image

from face_picker import journal, rename_ops
from face_picker.models import FolderResult, FolderStatus


def _img(path, color=(200, 200, 200)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 20), color).save(path)
    return path


def _result(folder, chosen, status=FolderStatus.AUTO):
    return FolderResult(
        folder=folder,
        images=sorted(folder.iterdir()) if folder.exists() else [],
        status=status,
        chosen=chosen,
        auto_chosen=chosen,
    )


# ------------------------------------------------------------------
# 計画
# ------------------------------------------------------------------


def test_plan_basic(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    src = _img(folder / "からあげ専ゅ店コッコ_03.jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans == [(src, folder / "顔写真.jpg")]


def test_plan_skips_unselected(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "料理.jpg")
    assert rename_ops.plan_renames([_result(folder, None)]) == []


def test_plan_skips_done_and_empty(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真.jpg")
    assert rename_ops.plan_renames([_result(folder, src, FolderStatus.DONE)]) == []
    assert rename_ops.plan_renames([_result(folder, src, FolderStatus.EMPTY)]) == []


def test_plan_skips_already_named(tmp_path):
    """既に「顔写真.jpg」なら計画に載らない（冪等）。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真.jpg")
    assert rename_ops.plan_renames([_result(folder, src)]) == []


def test_plan_avoids_existing_target(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    src = _img(folder / "別の写真.jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans == [(src, folder / "顔写真_1.jpg")]


def test_plan_lowercases_extension(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.PNG")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans[0][1].name == "顔写真.png"


# ------------------------------------------------------------------
# 実行
# ------------------------------------------------------------------


def test_commit_renames_file(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    src = _img(folder / "からあげ専ゅ店コッコ_03.jpg")

    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)

    assert summary["renamed"] == 1
    assert summary["failed"] == []
    assert not src.exists()
    assert (folder / "顔写真.jpg").exists()


def test_commit_records_journal(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "元の名前.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    batches = journal.load_batches(tmp_path)
    assert len(batches) == 1
    entry = batches[0].entries[0]
    assert entry.folder == "事業者"
    assert entry.original == "元の名前.jpg"
    assert entry.renamed == "顔写真.jpg"


def test_commit_collision_gets_suffix(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    src = _img(folder / "別の写真.jpg")

    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert (folder / "顔写真_1.jpg").exists()
    assert (folder / "顔写真.jpg").exists()  # 既存はそのまま


def test_commit_multiple_folders(tmp_path):
    results = []
    for name in ["事業者A", "事業者B", "事業者C"]:
        folder = tmp_path / name
        src = _img(folder / f"{name}_01.jpg")
        results.append(_result(folder, src))

    summary = rename_ops.commit_renames(results, tmp_path)
    assert summary["renamed"] == 3
    for name in ["事業者A", "事業者B", "事業者C"]:
        assert (tmp_path / name / "顔写真.jpg").exists()


def test_commit_missing_source_is_skipped(tmp_path):
    folder = tmp_path / "事業者"
    folder.mkdir()
    src = folder / "消えた.jpg"  # 作らない
    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert summary["skipped"] == 1
    assert summary["renamed"] == 0


def test_commit_cancel_keeps_journal_for_done_work(tmp_path):
    """途中キャンセルでも、成功した分は履歴に残り undo できること。"""
    results = []
    for i in range(4):
        folder = tmp_path / f"事業者{i}"
        src = _img(folder / f"写真{i}.jpg")
        results.append(_result(folder, src))

    cancel = threading.Event()

    def cb(current, total, msg):
        if current >= 2:
            cancel.set()

    summary = rename_ops.commit_renames(
        results, tmp_path, progress_cb=cb, cancel_event=cancel
    )
    assert summary["cancelled"] is True
    assert 0 < summary["renamed"] < 4

    batches = journal.load_batches(tmp_path)
    assert len(batches) == 1
    assert len(batches[0].entries) == summary["renamed"]


def test_commit_idempotent_rerun(tmp_path):
    """2 回目の実行では対象がなくなること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    renamed = folder / "顔写真.jpg"
    second = rename_ops.commit_renames([_result(folder, renamed)], tmp_path)
    assert second["total"] == 0
    assert second["renamed"] == 0


# ------------------------------------------------------------------
# 取り消し
# ------------------------------------------------------------------


def test_undo_restores_original_name(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    src = _img(folder / "からあげ専ゅ店コッコ_03.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert not src.exists()

    result = rename_ops.undo_batch(tmp_path)

    assert result["restored"] == 1
    assert result["failed"] == []
    assert src.exists(), "元のファイル名に戻っていない"
    assert not (folder / "顔写真.jpg").exists()


def test_undo_clears_journal_on_success(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    rename_ops.undo_batch(tmp_path)
    assert journal.load_batches(tmp_path) == []


def test_undo_multiple_folders(tmp_path):
    results = []
    originals = []
    for name in ["事業者A", "事業者B"]:
        folder = tmp_path / name
        src = _img(folder / f"{name}_01.jpg")
        originals.append(src)
        results.append(_result(folder, src))
    rename_ops.commit_renames(results, tmp_path)

    result = rename_ops.undo_batch(tmp_path)
    assert result["restored"] == 2
    assert all(p.exists() for p in originals)


def test_undo_without_history(tmp_path):
    result = rename_ops.undo_batch(tmp_path)
    assert result["restored"] == 0
    assert "履歴がありません" in result["message"]


def test_undo_fails_when_original_name_taken(tmp_path):
    """元の名前が既に使われていたら上書きせず failed に入れること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    # 元の名前を別ファイルで塞ぐ
    _img(folder / "写真.jpg", color=(10, 10, 10))

    result = rename_ops.undo_batch(tmp_path)
    assert result["restored"] == 0
    assert len(result["failed"]) == 1
    # 失敗した場合は履歴を消さない（再挑戦できる）
    assert len(journal.load_batches(tmp_path)) == 1


def test_undo_missing_file_is_skipped(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    (folder / "顔写真.jpg").unlink()

    result = rename_ops.undo_batch(tmp_path)
    assert result["skipped"] == 1
    assert result["restored"] == 0


def test_undo_specific_batch(tmp_path):
    folder_a = tmp_path / "事業者A"
    src_a = _img(folder_a / "A_01.jpg")
    first = rename_ops.commit_renames([_result(folder_a, src_a)], tmp_path)

    folder_b = tmp_path / "事業者B"
    src_b = _img(folder_b / "B_01.jpg")
    rename_ops.commit_renames([_result(folder_b, src_b)], tmp_path)

    rename_ops.undo_batch(tmp_path, batch_id=first["batch_id"])
    assert src_a.exists()
    assert (folder_b / "顔写真.jpg").exists()  # B は戻っていない


def test_undo_survives_restart(tmp_path):
    """履歴はディスク上にあるため、別インスタンスからでも undo できること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    # アプリ再起動を模して、履歴をディスクから読み直すだけの経路を使う
    batch = journal.latest_batch(tmp_path)
    assert batch is not None
    result = rename_ops.undo_batch(tmp_path, batch_id=batch.batch_id)
    assert result["restored"] == 1
    assert src.exists()


# ------------------------------------------------------------------
# 往復
# ------------------------------------------------------------------


def test_commit_undo_commit_cycle(tmp_path):
    """リネーム → 取り消し → 再リネーム が破綻なく回ること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "元写真.jpg")

    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert (folder / "顔写真.jpg").exists()

    rename_ops.undo_batch(tmp_path)
    assert src.exists()

    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert summary["renamed"] == 1
    assert (folder / "顔写真.jpg").exists()
    assert not src.exists()
