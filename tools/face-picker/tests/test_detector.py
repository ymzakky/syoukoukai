"""detector のテスト。

検出精度そのものをユニットテストで守るのは筋が悪いため、ここはスモーク扱いに
留め、`slow` マークで日常実行から外せるようにする。矩形演算（IoU・重複統合）
は純粋な計算なので通常のテストとして扱う。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from face_picker import detector, image_io
from face_picker.models import FaceBox

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts import synthetic  # noqa: E402


def _gray(pil):
    bgr = np.ascontiguousarray(np.asarray(pil.convert("RGB"))[:, :, ::-1])
    return image_io.to_gray(bgr)


# ------------------------------------------------------------------
# 矩形演算（純粋計算）
# ------------------------------------------------------------------


def test_iou_identical_boxes():
    a = FaceBox(0, 0, 10, 10)
    assert detector._iou(a, FaceBox(0, 0, 10, 10)) == pytest.approx(1.0)


def test_iou_disjoint_boxes():
    assert detector._iou(FaceBox(0, 0, 10, 10), FaceBox(50, 50, 10, 10)) == 0.0


def test_dedupe_keeps_largest():
    boxes = [FaceBox(0, 0, 100, 100), FaceBox(2, 2, 98, 98), FaceBox(500, 500, 40, 40)]
    kept = detector.dedupe_boxes(boxes)
    assert len(kept) == 2
    assert kept[0].area == 100 * 100


def test_dedupe_empty():
    assert detector.dedupe_boxes([]) == []


# ------------------------------------------------------------------
# 検出スモーク（合成顔）
# ------------------------------------------------------------------


@pytest.mark.slow
def test_detects_synthetic_face():
    """陰影ベースの合成顔が検出できること。

    硬い図形（楕円＋点）では検出されないことを実測済みのため、
    scripts/synthetic.py はガウシアン陰影で顔を描いている。
    """
    pytest.importorskip("cv2")
    faces = detector.detect_faces(_gray(synthetic.make_face_image()))
    assert len(faces) >= 1


@pytest.mark.slow
@pytest.mark.parametrize("scale", [0.7, 1.0, 1.25])
def test_detects_face_at_various_sizes(scale):
    pytest.importorskip("cv2")
    pil = synthetic.make_face_image(face_scale=scale)
    assert len(detector.detect_faces(_gray(pil))) >= 1


@pytest.mark.slow
def test_no_false_positive_on_food_images():
    """顔のない画像で誤検出が出ないこと（緩め: 過半数で 0 件）。

    環境やカスケードのバージョンで揺れうるため、厳密な 0 件ではなく
    「大半で誤検出が出ない」ことを確認する。
    """
    pytest.importorskip("cv2")
    zero = 0
    for seed in range(1, 7):
        found = detector.detect_faces(_gray(synthetic.make_food_image(seed=seed)))
        zero += 1 if not found else 0
    assert zero >= 4, f"料理画像 6 枚中 {6 - zero} 枚で誤検出"


@pytest.mark.slow
def test_no_false_positive_on_plain_image():
    pytest.importorskip("cv2")
    assert detector.detect_faces(_gray(synthetic.make_plain_image())) == []


@pytest.mark.slow
def test_eyes_and_frontal_on_synthetic_face():
    """目検出・正面判定が例外なく動くこと（値そのものは環境依存）。"""
    pytest.importorskip("cv2")
    gray = _gray(synthetic.make_face_image(face_scale=1.25))
    faces = detector.detect_faces(gray)
    if not faces:
        pytest.skip("この環境では合成顔が検出されなかった")
    assert 0 <= detector.detect_eyes(gray, faces[0]) <= 2
    assert isinstance(detector.is_frontal(gray, faces[0]), bool)


def test_detect_eyes_out_of_bounds_box():
    """画像外の矩形を渡しても例外にならず 0 を返すこと。"""
    pytest.importorskip("cv2")
    gray = _gray(synthetic.make_plain_image(size=(50, 50)))
    assert detector.detect_eyes(gray, FaceBox(900, 900, 10, 10)) == 0
