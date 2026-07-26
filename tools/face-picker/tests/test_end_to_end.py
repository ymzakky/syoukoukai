"""実画像を使った通し確認（生成 → 解析 → リネーム → 取り消し）。

検出器を含む実挙動を確認するため slow マーク付き。スコアの調整で
「本物の顔写真が棄却される」退行が起きたら、ここで気付けるようにする。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from face_picker import folder_scanner, journal, ledger, pipeline, rename_ops
from face_picker.models import FolderStatus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import synthetic  # noqa: E402

pytestmark = pytest.mark.slow


def _build_sample(base: Path) -> None:
    """顔写真 1 枚 + 料理 2 枚のフォルダを 3 つ作る。"""
    for i, name in enumerate(["からあげ専門店コッコ", "けんちん汁の会", "たこ焼き山田"]):
        folder = base / name
        folder.mkdir(parents=True)
        synthetic.make_food_image(seed=i * 10 + 1).save(folder / f"{name}_01.jpg")
        synthetic.make_face_image(face_scale=1.25, seed=i).save(
            folder / f"{name}_02.jpg"
        )
        synthetic.make_food_image(seed=i * 10 + 2).save(folder / f"{name}_03.jpg")


def test_full_cycle_detect_rename_undo(tmp_path):
    pytest.importorskip("cv2")
    _build_sample(tmp_path)

    # --- 解析 ---
    results = pipeline.analyze_all(tmp_path)
    assert len(results) == 3
    auto = [r for r in results if r.status is FolderStatus.AUTO]
    assert len(auto) == 3, "本物の顔写真が自動確定されていない"
    for r in auto:
        assert r.chosen.name.endswith("_02.jpg"), f"誤った写真を選んでいる: {r.chosen.name}"

    # --- リネーム ---
    summary = rename_ops.commit_renames(results, tmp_path)
    assert summary["renamed"] == 3
    assert summary["failed"] == []
    for folder in folder_scanner.list_business_folders(tmp_path):
        target = folder_scanner.existing_target(folder)
        assert target is not None
        # 元のファイル名がリネーム後の名前に残っていること
        assert (
            folder_scanner.original_stem_from_target(target) == f"{folder.name}_02"
        )

    # --- 再解析すると処理済みとしてスキップされる（冪等） ---
    again = pipeline.analyze_all(tmp_path)
    assert all(r.status is FolderStatus.DONE for r in again)

    # --- 取り消し ---
    undo = rename_ops.undo_batch(tmp_path)
    assert undo["restored"] == 3
    assert undo["failed"] == []
    for folder in folder_scanner.list_business_folders(tmp_path):
        assert folder_scanner.existing_target(folder) is None
        assert (folder / f"{folder.name}_02.jpg").exists()
    assert journal.load_batches(tmp_path) == []

    # --- 履歴は消えても、台帳には元のファイル名が残る ---
    rows = ledger.read_rows(tmp_path)
    renamed_rows = [r for r in rows if r["event"] == "rename"]
    undo_rows = [r for r in rows if r["event"] == "undo"]
    assert len(renamed_rows) == 3
    assert len(undo_rows) == 3, "取り消した事実が台帳に残っていない"
    assert {r["original_name"] for r in undo_rows} == {
        f"{name}_02.jpg"
        for name in ["からあげ専門店コッコ", "けんちん汁の会", "たこ焼き山田"]
    }


def test_folder_without_face_stays_unresolved(tmp_path):
    """顔のないフォルダは自動確定されず、手動選択の候補が残ること。"""
    pytest.importorskip("cv2")
    folder = tmp_path / "ケバブハウス八王子"
    folder.mkdir()
    for i in range(3):
        synthetic.make_food_image(seed=i).save(folder / f"料理_{i:02d}.jpg")

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.UNRESOLVED
    assert result.chosen is None
    assert len(result.candidates) == 3, "手動選択用の候補が残っていない"


def test_manual_choice_then_rename(tmp_path):
    """自動で決まらなかったフォルダを手動選択してリネームできること。"""
    pytest.importorskip("cv2")
    folder = tmp_path / "たい焼き ひらき"
    folder.mkdir()
    for i in range(2):
        synthetic.make_food_image(seed=i + 40).save(folder / f"料理_{i:02d}.jpg")

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.UNRESOLVED

    manual = folder / "料理_01.jpg"
    result.choose(manual)
    assert result.status is FolderStatus.AUTO
    assert result.overridden

    summary = rename_ops.commit_renames([result], tmp_path)
    assert summary["renamed"] == 1
    assert (folder / "顔写真_料理_01.jpg").exists()
