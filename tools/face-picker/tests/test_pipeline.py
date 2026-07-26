"""pipeline の統合テスト。

顔検出は monkeypatch でスタブ化し、検出器の気まぐれに左右されずに
ステータス分岐（AUTO / UNRESOLVED / DONE / EMPTY）を確定的に検証する。
"""

from __future__ import annotations

import threading

import numpy as np
import pytest
from PIL import Image

from face_picker import pipeline
from face_picker.models import FaceBox, FolderStatus


def _img(path, size=(300, 380), color=(235, 235, 235)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


@pytest.fixture
def stub_detector(monkeypatch):
    """指定したファイル名にだけ顔があることにするスタブを仕込む。

    使い方: ``stub_detector({"正解.jpg": FaceBox(...)})``
    """

    def install(face_map, eyes=2, frontal=True):
        state = {"current": None}

        def fake_load_bgr(path, max_side=None):
            state["current"] = str(path)
            # 無地の白背景（plainness が高くなる）
            return np.full((380, 300, 3), 235, np.uint8)

        def fake_to_gray(bgr):
            return np.zeros(bgr.shape[:2], np.uint8)

        def fake_detect_faces(gray, params=None):
            from pathlib import Path

            name = Path(state["current"]).name
            box = face_map.get(name)
            return [box] if box else []

        monkeypatch.setattr(pipeline.image_io, "load_bgr", fake_load_bgr)
        monkeypatch.setattr(pipeline.image_io, "to_gray", fake_to_gray)
        monkeypatch.setattr(pipeline.detector, "detect_faces", fake_detect_faces)
        monkeypatch.setattr(pipeline.detector, "detect_eyes", lambda g, f: eyes)
        monkeypatch.setattr(pipeline.detector, "is_frontal", lambda g, f: frontal)

    return install


# 中央・適切な大きさの顔（高スコアになる）
GOOD_FACE = FaceBox(80, 90, 140, 175)
# 端の小さな顔（低スコアになる）
POOR_FACE = FaceBox(5, 5, 30, 35)


# ------------------------------------------------------------------
# ステータス分岐
# ------------------------------------------------------------------


def test_folder_with_clear_face_is_auto(tmp_path, stub_detector):
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "料理_01.jpg")
    _img(folder / "顔_02.jpg")
    _img(folder / "料理_03.jpg")
    stub_detector({"顔_02.jpg": GOOD_FACE})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.AUTO
    assert result.chosen.name == "顔_02.jpg"
    assert result.auto_chosen == result.chosen
    assert not result.overridden


def test_folder_without_face_is_unresolved(tmp_path, stub_detector):
    folder = tmp_path / "けんちん汁の会"
    _img(folder / "料理_01.jpg")
    _img(folder / "料理_02.jpg")
    stub_detector({})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.UNRESOLVED
    assert result.chosen is None
    assert "顔を検出できません" in result.note
    # 手動選択できるよう、候補自体は残っていること
    assert len(result.candidates) == 2


def test_low_score_face_is_unresolved(tmp_path, stub_detector):
    """顔は見つかってもスコアが低ければ自動採用しない。"""
    folder = tmp_path / "事業者"
    _img(folder / "遠景_01.jpg")
    stub_detector({"遠景_01.jpg": POOR_FACE})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.UNRESOLVED
    assert "しきい値" in result.note


def test_empty_folder(tmp_path, stub_detector):
    folder = tmp_path / "空の事業者"
    folder.mkdir()
    stub_detector({})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.EMPTY
    assert result.chosen is None


def test_already_done_folder_is_skipped(tmp_path, stub_detector):
    """顔写真.* が既にあるフォルダは検出せずスキップされること（冪等性）。"""
    folder = tmp_path / "処理済み事業者"
    _img(folder / "顔写真.jpg")
    _img(folder / "料理_01.jpg")

    called = {"n": 0}

    def counting_detect(gray, params=None):
        called["n"] += 1
        return []

    stub_detector({})
    import face_picker.pipeline as p

    p.detector.detect_faces = counting_detect

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.DONE
    assert result.chosen.name == "顔写真.jpg"
    assert called["n"] == 0, "処理済みフォルダで検出が走っている"


def test_skip_done_false_reanalyzes(tmp_path, stub_detector):
    folder = tmp_path / "処理済み事業者"
    _img(folder / "顔写真.jpg")
    _img(folder / "別候補.jpg")
    stub_detector({"別候補.jpg": GOOD_FACE})

    result = pipeline.analyze_folder(folder, skip_done=False)
    assert result.status is FolderStatus.AUTO
    assert result.chosen.name == "別候補.jpg"


# ------------------------------------------------------------------
# 複数候補（決定3: 最有力の1枚を自動採用）
# ------------------------------------------------------------------


def test_multiple_faces_picks_highest(tmp_path, stub_detector):
    folder = tmp_path / "事業者"
    _img(folder / "小さい顔_01.jpg")
    _img(folder / "良い顔_02.jpg")
    stub_detector({"小さい顔_01.jpg": FaceBox(10, 10, 60, 75), "良い顔_02.jpg": GOOD_FACE})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.AUTO
    assert result.chosen.name == "良い顔_02.jpg"


def test_close_call_is_flagged(tmp_path, stub_detector):
    """同等の顔写真が 2 枚 → 採用はするが僅差フラグを立てる。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔A_01.jpg")
    _img(folder / "顔B_02.jpg")
    stub_detector({"顔A_01.jpg": GOOD_FACE, "顔B_02.jpg": GOOD_FACE})

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.AUTO
    assert result.close_call is True
    assert "要確認" in result.note


# ------------------------------------------------------------------
# 全体走査・進捗・キャンセル
# ------------------------------------------------------------------


def test_analyze_all_reports_progress(tmp_path, stub_detector):
    for name in ["事業者A", "事業者B", "事業者C"]:
        _img(tmp_path / name / "顔_01.jpg")
    stub_detector({"顔_01.jpg": GOOD_FACE})

    seen = []
    results = pipeline.analyze_all(
        tmp_path, progress_cb=lambda c, t, m: seen.append((c, t))
    )
    assert len(results) == 3
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_analyze_all_cancel_keeps_partial(tmp_path, stub_detector):
    """キャンセルしても、それまでの結果は破棄されないこと。"""
    for name in ["事業者A", "事業者B", "事業者C"]:
        _img(tmp_path / name / "顔_01.jpg")
    stub_detector({"顔_01.jpg": GOOD_FACE})

    cancel = threading.Event()

    def cb(current, total, msg):
        if current >= 2:
            cancel.set()

    results = pipeline.analyze_all(tmp_path, progress_cb=cb, cancel_event=cancel)
    assert 0 < len(results) < 3


def test_analyze_all_empty_base(tmp_path, stub_detector):
    stub_detector({})
    assert pipeline.analyze_all(tmp_path) == []


# ------------------------------------------------------------------
# 再判定（しきい値変更）
# ------------------------------------------------------------------


def test_rescore_raises_threshold_makes_unresolved(tmp_path, stub_detector):
    folder = tmp_path / "事業者"
    _img(folder / "顔_01.jpg")
    stub_detector({"顔_01.jpg": GOOD_FACE})

    results = [pipeline.analyze_folder(folder)]
    assert results[0].status is FolderStatus.AUTO

    rescored = pipeline.rescore_all(results, accept_threshold=0.99)
    assert rescored[0].status is FolderStatus.UNRESOLVED


def test_rescore_preserves_manual_override(tmp_path, stub_detector):
    """手動で選び直した行は再判定で上書きされないこと。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔_01.jpg")
    _img(folder / "別_02.jpg")
    stub_detector({"顔_01.jpg": GOOD_FACE})

    result = pipeline.analyze_folder(folder)
    manual = folder / "別_02.jpg"
    result.choose(manual)
    assert result.overridden

    rescored = pipeline.rescore_all([result], accept_threshold=0.99)
    assert rescored[0].chosen == manual
    assert rescored[0].status is FolderStatus.AUTO


def test_count_by_status(tmp_path, stub_detector):
    _img(tmp_path / "良い事業者" / "顔_01.jpg")
    _img(tmp_path / "不明事業者" / "料理_01.jpg")
    (tmp_path / "空事業者").mkdir()
    stub_detector({"顔_01.jpg": GOOD_FACE})

    counts = pipeline.count_by_status(pipeline.analyze_all(tmp_path))
    assert counts[FolderStatus.AUTO] == 1
    assert counts[FolderStatus.UNRESOLVED] == 1
    assert counts[FolderStatus.EMPTY] == 1


# ------------------------------------------------------------------
# 異常系
# ------------------------------------------------------------------


def test_unreadable_image_does_not_crash(tmp_path, monkeypatch):
    folder = tmp_path / "事業者"
    _img(folder / "壊れた_01.jpg")
    monkeypatch.setattr(pipeline.image_io, "load_bgr", lambda p, max_side=None: None)

    result = pipeline.analyze_folder(folder)
    assert result.status is FolderStatus.UNRESOLVED
    assert result.candidates[0].error is not None
