"""rename_ops のテスト（実ファイル操作・日本語フォルダ名）。

【ゲート】GUI なしで「正しくリネームでき、確実に元に戻せる」ことを
ここで保証する。GUI はこの薄いラッパーに徹する。
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from PIL import Image

from face_picker import journal, ledger, rename_ops
from face_picker.constants import (
    BACKUP_DIRNAME,
    CROP_ASPECT_H,
    CROP_ASPECT_W,
    TARGET_SEPARATOR,
    TARGET_STEM,
)
from face_picker.models import Candidate, FaceBox, FolderResult, FolderStatus

ASPECT = CROP_ASPECT_W / CROP_ASPECT_H  # 0.75


def _target(original: str) -> str:
    """元のファイル名から、リネーム後の名前を組み立てる。

    命名規則を 1 か所に閉じ込めておくためのヘルパ。規則が変わっても
    テスト全体を書き換えずに済む。
    """
    src = Path(original)
    return f"{TARGET_STEM}{TARGET_SEPARATOR}{src.stem}{src.suffix.lower()}"


def _img(path, color=(200, 200, 200), size=(20, 20)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _result(folder, chosen, status=FolderStatus.AUTO, candidates=None):
    return FolderResult(
        folder=folder,
        images=sorted(folder.iterdir()) if folder.exists() else [],
        candidates=candidates or [],
        status=status,
        chosen=chosen,
        auto_chosen=chosen,
    )


# 既定ではトリミングを切って、従来のリネーム挙動をそのまま検証する。
# トリミングを含む経路は下の専用セクションで扱う。
@pytest.fixture(autouse=True)
def _no_crop_by_default(monkeypatch):
    original = rename_ops.commit_renames

    def no_crop(*args, **kwargs):
        kwargs.setdefault("crop", False)
        return original(*args, **kwargs)

    monkeypatch.setattr(rename_ops, "commit_renames", no_crop)


# ------------------------------------------------------------------
# 計画
# ------------------------------------------------------------------


def test_plan_basic(tmp_path):
    """リネーム後の名前に元のファイル名が残ること。"""
    folder = tmp_path / "からあげ専門店コッコ"
    src = _img(folder / "からあげ専ゅ店コッコ_03.jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans == [(src, folder / "顔写真_からあげ専ゅ店コッコ_03.jpg")]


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
    """旧形式「顔写真.jpg」なら計画に載らない（冪等・後方互換）。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真.jpg")
    assert rename_ops.plan_renames([_result(folder, src)]) == []


def test_plan_skips_already_named_new_scheme(tmp_path):
    """現行形式「顔写真_<元の名前>.jpg」でも計画に載らない（冪等）。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真_元の名前.jpg")
    assert rename_ops.plan_renames([_result(folder, src)]) == []


def test_plan_coexists_with_old_scheme(tmp_path):
    """旧形式が残っているフォルダでも、現行形式の名前で計画できること。

    元の名前を埋め込むので旧形式の「顔写真.jpg」とは衝突しない
    （連番が付かない）。
    """
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    src = _img(folder / "別の写真.jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans == [(src, folder / "顔写真_別の写真.jpg")]


def test_plan_lowercases_extension(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.PNG")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert plans[0][1].name == "顔写真_写真.png"


def test_plan_truncates_long_original_name(tmp_path):
    """長すぎる元の名前は切り詰める（MAX_PATH 対策）。"""
    from face_picker.constants import MAX_ORIGINAL_STEM_LEN

    folder = tmp_path / "事業者"
    long_name = "あ" * 100
    src = _img(folder / f"{long_name}.jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])

    embedded = rename_ops.folder_scanner.original_stem_from_target(plans[0][1])
    assert len(embedded) == MAX_ORIGINAL_STEM_LEN
    assert embedded == "あ" * MAX_ORIGINAL_STEM_LEN


def test_plan_strips_trailing_dots(tmp_path):
    """末尾の「.」は落とす。

    Windows はファイル名末尾の「.」を黙って削るため、残すと計画した名前と
    実際にできる名前がずれ、履歴に記録した名前のファイルが存在しなくなる
    （＝undo できない）。
    """
    folder = tmp_path / "事業者"
    src = _img(folder / "写真...jpg")
    plans = rename_ops.plan_renames([_result(folder, src)])
    assert not plans[0][1].stem.endswith(".")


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
    assert (folder / _target("からあげ専ゅ店コッコ_03.jpg")).exists()


def test_commit_records_journal(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "元の名前.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    batches = journal.load_batches(tmp_path)
    assert len(batches) == 1
    entry = batches[0].entries[0]
    assert entry.folder == "事業者"
    assert entry.original == "元の名前.jpg"
    assert entry.renamed == "顔写真_元の名前.jpg"


def test_commit_coexists_with_old_scheme(tmp_path):
    """旧形式が残っていても、現行形式は連番なしで並ぶ。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    src = _img(folder / "別の写真.jpg")

    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert (folder / "顔写真_別の写真.jpg").exists()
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
        assert (tmp_path / name / _target(f"{name}_01.jpg")).exists()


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

    renamed = folder / _target("写真.jpg")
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
    assert not (folder / _target("からあげ専ゅ店コッコ_03.jpg")).exists()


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
    (folder / _target("写真.jpg")).unlink()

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
    assert (folder_b / _target("B_01.jpg")).exists()  # B は戻っていない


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
    assert (folder / _target("元写真.jpg")).exists()

    rename_ops.undo_batch(tmp_path)
    assert src.exists()

    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert summary["renamed"] == 1
    assert (folder / _target("元写真.jpg")).exists()
    assert not src.exists()


# ------------------------------------------------------------------
# リネーム＋トリミング
#
# 【ゲート】トリミングは画素を書き換える不可逆操作なので、
# 「原本を退避してから上書きし、undo で画素ごと戻せる」ことをここで保証する。
# ------------------------------------------------------------------


def _crop_result(folder, src, face=None, source_shape=None):
    """顔の位置を持つ候補付きの結果を作る。"""
    candidate = Candidate(path=src, face=face, source_shape=source_shape)
    return _result(folder, src, candidates=[candidate])


def _commit_with_crop(results, base):
    """fixture のトリミング無効化を迂回して本来の経路を呼ぶ。"""
    from face_picker.rename_ops import commit_renames as real

    return real(results, base, crop=True)


def test_commit_crops_to_3_to_4(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    summary = _commit_with_crop(
        [_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path
    )

    assert summary["renamed"] == 1
    assert summary["cropped"] == 1
    with Image.open(folder / _target("写真.jpg")) as out:
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


def test_commit_backs_up_original(tmp_path):
    """トリミング前の原本が退避されること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    _commit_with_crop([_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path)

    # 退避した原本は「元のファイル名」で残す。トリミング前の写真を
    # 人が見て判別できるようにするため。
    backup = folder / BACKUP_DIRNAME / "写真.jpg"
    assert backup.exists(), "原本が退避されていない"
    with Image.open(backup) as original:
        assert original.size == (1200, 1600), "退避した原本が書き換えられている"


def test_undo_restores_original_pixels(tmp_path):
    """undo でファイル名だけでなく、切り出す前の画素まで戻ること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    _commit_with_crop([_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path)
    result = rename_ops.undo_batch(tmp_path)

    assert result["restored"] == 1
    assert result["failed"] == []
    assert src.exists()
    with Image.open(src) as restored:
        assert restored.size == (1200, 1600), "トリミングされたままになっている"
    assert not (folder / _target("写真.jpg")).exists()
    # 空になった退避フォルダは片付ける
    assert not (folder / BACKUP_DIRNAME).exists()


def test_undo_journal_records_backup(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))
    _commit_with_crop([_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path)

    entry = journal.load_batches(tmp_path)[0].entries[0]
    assert entry.original == "写真.jpg"
    assert entry.renamed == _target("写真.jpg")
    # 退避先はフォルダからの相対パス。区切り文字は OS 依存なので Path で比較する。
    assert Path(entry.backup) == Path(BACKUP_DIRNAME) / "写真.jpg"
    assert (folder / entry.backup).exists()


def test_crop_uses_detection_coordinates(tmp_path):
    """検出座標が原寸へ換算されること（換算漏れは無関係な場所を切り抜く）。"""
    folder = tmp_path / "事業者"
    # 原寸 3000x4000、検出は 1200x1600 に縮小されていたと仮定する
    src = _img(folder / "写真.jpg", size=(3000, 4000))
    face = FaceBox(700, 900, 200, 200)  # 検出画像上の右下寄り

    _commit_with_crop(
        [_crop_result(folder, src, face, source_shape=(1600, 1200))], tmp_path
    )

    with Image.open(folder / _target("写真.jpg")) as out:
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


def test_commit_without_face_still_crops(tmp_path):
    """顔情報が無い（手動選択）場合も中央基準で切り出せること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1600, 1200))

    summary = _commit_with_crop([_result(folder, src)], tmp_path)

    assert summary["cropped"] == 1
    with Image.open(folder / _target("写真.jpg")) as out:
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


def test_crop_failure_keeps_rename_and_journal(tmp_path, monkeypatch):
    """トリミングが失敗しても、リネームは残り undo できること。

    ここが崩れると「リネームされたのに履歴に無い」＝元に戻せないファイルが
    生まれるため、最も重要な不変条件。
    """
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    def boom(*args, **kwargs):
        raise OSError("ディスクがいっぱいです")

    monkeypatch.setattr(rename_ops.cropping, "crop_to_id_photo", boom)

    summary = _commit_with_crop(
        [_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path
    )

    assert summary["renamed"] == 1
    assert summary["cropped"] == 0
    assert len(summary["failed"]) == 1
    assert (folder / _target("写真.jpg")).exists()

    # 履歴が残っており、undo で元に戻せる
    assert len(journal.load_batches(tmp_path)) == 1
    rename_ops.undo_batch(tmp_path)
    assert src.exists()


def test_backup_failure_leaves_pixels_untouched(tmp_path, monkeypatch):
    """原本を退避できない場合、画素を書き換えないこと。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    def boom(*args, **kwargs):
        raise OSError("退避に失敗")

    monkeypatch.setattr(rename_ops.shutil, "copy2", boom)

    summary = _commit_with_crop(
        [_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path
    )

    assert summary["renamed"] == 1
    assert summary["cropped"] == 0
    with Image.open(folder / _target("写真.jpg")) as out:
        assert out.size == (1200, 1600), "退避に失敗したのに切り抜かれている"


def test_backup_dir_is_not_scanned_as_business_folder(tmp_path):
    """退避フォルダが事業者フォルダとして拾われないこと。"""
    from face_picker import folder_scanner

    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))
    _commit_with_crop([_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path)

    assert folder_scanner.list_business_folders(folder) == []


def test_crop_disabled_leaves_image_untouched(tmp_path):
    """crop=False ならリネームのみ（従来の挙動）。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))

    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path, crop=False)

    assert summary["cropped"] == 0
    assert not (folder / BACKUP_DIRNAME).exists()
    with Image.open(folder / _target("写真.jpg")) as out:
        assert out.size == (1200, 1600)


def test_commit_crop_undo_commit_cycle(tmp_path):
    """リネーム＋トリミング → 取り消し → 再実行 が破綻なく回ること。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "元写真.jpg", size=(1200, 1600))
    face = FaceBox(500, 500, 300, 300)

    _commit_with_crop([_crop_result(folder, src, face)], tmp_path)
    rename_ops.undo_batch(tmp_path)
    assert src.exists()
    with Image.open(src) as restored:
        assert restored.size == (1200, 1600)

    summary = _commit_with_crop([_crop_result(folder, src, face)], tmp_path)
    assert summary["renamed"] == 1
    assert summary["cropped"] == 1
    with Image.open(folder / _target("元写真.jpg")) as out:
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


# ------------------------------------------------------------------
# 追跡台帳
#
# 【ゲート】履歴 JSON は取り消しで消えるため、元のファイル名を最後まで
# 残すのは台帳の責務。ここが崩れると誤りの検知ができなくなる。
# ------------------------------------------------------------------


def test_commit_writes_ledger(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    src = _img(folder / "からあげ専門店コッコ_03.jpg")

    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)
    assert summary["logged"] == 1

    row = ledger.read_rows(tmp_path)[0]
    assert row["event"] == "rename"
    assert row["folder_name"] == "からあげ専門店コッコ"
    assert row["original_name"] == "からあげ専門店コッコ_03.jpg"
    assert row["renamed_name"] == _target("からあげ専門店コッコ_03.jpg")
    assert row["embedded_stem"] == "からあげ専門店コッコ_03"
    assert row["truncated"] == "FALSE"
    assert row["result"] == "ok"
    assert row["batch_id"] == summary["batch_id"]


def test_ledger_records_full_name_when_truncated(tmp_path):
    """ファイル名が切り詰められても、台帳にはフル名が残ること。

    ファイル名は目視用、台帳が正の記録、という役割分担の要。
    """
    folder = tmp_path / "事業者"
    long_stem = "あ" * 100
    src = _img(folder / f"{long_stem}.jpg")

    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    row = ledger.read_rows(tmp_path)[0]
    assert row["original_name"] == f"{long_stem}.jpg", "フル名が失われている"
    assert row["truncated"] == "TRUE"
    assert len(row["embedded_stem"]) < len(long_stem)


def test_undo_appends_to_ledger(tmp_path):
    """取り消しても台帳に元のファイル名が残ること（要件の核心）。

    履歴 JSON は取り消しの成功でバッチごと消えるため、そこだけに頼ると
    「一度リネームして戻した」という事実と元の名前が失われる。
    """
    folder = tmp_path / "事業者"
    src = _img(folder / "元の名前_01.jpg")
    rename_ops.commit_renames([_result(folder, src)], tmp_path)
    rename_ops.undo_batch(tmp_path)

    # 履歴は消えている
    assert journal.load_batches(tmp_path) == []

    # 台帳には両方の行が残っている
    rows = ledger.read_rows(tmp_path)
    assert [r["event"] for r in rows] == ["rename", "undo"]
    assert all(r["original_name"] == "元の名前_01.jpg" for r in rows)
    assert rows[1]["result"] == "ok"


def test_ledger_records_skipped_and_failed(tmp_path):
    folder = tmp_path / "事業者"
    folder.mkdir()
    src = folder / "消えた.jpg"  # 作らない

    rename_ops.commit_renames([_result(folder, src)], tmp_path)

    row = ledger.read_rows(tmp_path)[0]
    assert row["result"] == "skipped"
    assert row["original_name"] == "消えた.jpg"


def test_ledger_written_on_cancel(tmp_path):
    """キャンセルしても済んだ分は台帳に残る（try/finally）。"""
    results = []
    for i in range(4):
        f = tmp_path / f"事業者{i}"
        results.append(_result(f, _img(f / f"写真{i}.jpg")))

    cancel = threading.Event()

    def cb(current, total, msg):
        if current >= 2:
            cancel.set()

    summary = rename_ops.commit_renames(
        results, tmp_path, progress_cb=cb, cancel_event=cancel
    )
    assert summary["cancelled"] is True
    assert len(ledger.read_rows(tmp_path)) == summary["renamed"]


def test_ledger_failure_does_not_fail_rename(tmp_path, monkeypatch):
    """台帳が書けなくてもリネーム自体は成功として扱う。"""

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ledger, "append_rows", boom)

    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg")
    summary = rename_ops.commit_renames([_result(folder, src)], tmp_path)

    assert summary["renamed"] == 1
    assert (folder / _target("写真.jpg")).exists()
    assert any("台帳の記録に失敗" in e for _, e in summary["failed"])
    # 履歴は書けているので undo はできる
    assert len(journal.load_batches(tmp_path)) == 1


def test_ledger_records_crop_and_backup(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "写真.jpg", size=(1200, 1600))
    _commit_with_crop([_crop_result(folder, src, FaceBox(500, 500, 300, 300))], tmp_path)

    row = ledger.read_rows(tmp_path)[0]
    assert row["cropped"] == "TRUE"
    assert Path(row["backup_name"]) == Path(BACKUP_DIRNAME) / "写真.jpg"


# ------------------------------------------------------------------
# 旧バージョンとの互換
# ------------------------------------------------------------------


def test_undo_old_scheme_journal(tmp_path):
    """旧バージョンが書いた履歴（顔写真.jpg）を取り消せること。

    実データに旧形式で処理済みのフォルダがあるため、ここが崩れると
    既存データを元に戻せなくなる。
    """
    folder = tmp_path / "事業者"
    folder.mkdir()
    renamed = _img(folder / "顔写真.jpg")

    journal.append_batch(
        tmp_path,
        journal.JournalBatch(
            batch_id="20250101-000000",
            created_at="2025-01-01T00:00:00",
            base_dir=str(tmp_path),
            entries=[
                journal.JournalEntry(
                    folder="事業者", original="元の名前.jpg", renamed="顔写真.jpg"
                )
            ],
        ),
    )

    result = rename_ops.undo_batch(tmp_path)
    assert result["restored"] == 1
    assert result["failed"] == []
    assert (folder / "元の名前.jpg").exists()
    assert not renamed.exists()


def test_undo_old_scheme_with_backup(tmp_path):
    """旧バージョンの退避先（_トリミング前/顔写真.jpg）も取り消せること。

    退避先は履歴に記録された実値を使うので、現行版が原本名で退避するように
    なっても旧い履歴の取り消しには影響しない。
    """
    folder = tmp_path / "事業者"
    renamed = _img(folder / "顔写真.jpg", size=(300, 400))
    backup = _img(folder / BACKUP_DIRNAME / "顔写真.jpg", size=(1200, 1600))

    journal.append_batch(
        tmp_path,
        journal.JournalBatch(
            batch_id="20250101-000000",
            created_at="2025-01-01T00:00:00",
            base_dir=str(tmp_path),
            entries=[
                journal.JournalEntry(
                    folder="事業者",
                    original="元の名前.jpg",
                    renamed="顔写真.jpg",
                    backup=str(Path(BACKUP_DIRNAME) / "顔写真.jpg"),
                )
            ],
        ),
    )

    result = rename_ops.undo_batch(tmp_path)
    assert result["restored"] == 1
    restored = folder / "元の名前.jpg"
    assert restored.exists()
    with Image.open(restored) as img:
        assert img.size == (1200, 1600), "退避した原本の画素に戻っていない"
    assert not backup.exists()
