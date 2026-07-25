"""image_io の回帰テスト。

最重要は「日本語パスで読み込めること」。cv2.imread はこれに失敗するため、
PIL 経由の実装から退行していないことをここで固定する。
"""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from face_picker import image_io


def _save(path, size=(60, 40), color=(255, 0, 0)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


# ------------------------------------------------------------------
# 日本語パス（cv2.imread 回帰テスト）
# ------------------------------------------------------------------


def test_load_bgr_japanese_path(tmp_path):
    """日本語のフォルダ名・ファイル名でも読み込めること。"""
    p = _save(tmp_path / "からあげ専門店コッコ" / "顔写真候補_01.jpg")
    arr = image_io.load_bgr(p)
    assert arr is not None, "日本語パスで読み込めていない（cv2.imread への退行）"
    assert arr.shape == (40, 60, 3)


def test_cv2_imread_fails_on_japanese_path(tmp_path):
    """cv2.imread が日本語パスで失敗することを明示的に記録する。

    この前提が崩れた（OpenCV 側が対応した）場合は失敗するが、
    その場合でも load_bgr の実装を変える必要はない。
    """
    cv2 = pytest.importorskip("cv2")
    p = _save(tmp_path / "事業者名テスト" / "画像.jpg")
    assert cv2.imread(str(p)) is None


def test_load_bgr_is_bgr_order(tmp_path):
    """RGB ではなく BGR で返ること（純赤 → [0, 0, 255]）。"""
    p = _save(tmp_path / "赤.png", size=(4, 4), color=(255, 0, 0))
    arr = image_io.load_bgr(p)
    assert arr is not None
    assert list(arr[0, 0]) == [0, 0, 255]


def test_load_bgr_is_contiguous(tmp_path):
    """cv2 に渡せるよう連続配列であること。"""
    p = _save(tmp_path / "連続.png")
    arr = image_io.load_bgr(p)
    assert arr is not None
    assert arr.flags["C_CONTIGUOUS"]


# ------------------------------------------------------------------
# 縮小・EXIF・異常系
# ------------------------------------------------------------------


def test_load_bgr_downscales(tmp_path):
    p = _save(tmp_path / "大.png", size=(2000, 1000))
    arr = image_io.load_bgr(p, max_side=1200)
    assert arr is not None
    assert max(arr.shape[:2]) <= 1200
    # アスペクト比が保たれていること
    assert arr.shape[1] == 1200 and arr.shape[0] == 600


def test_load_bgr_no_upscale(tmp_path):
    """max_side より小さい画像は拡大しない。"""
    p = _save(tmp_path / "小.png", size=(50, 30))
    arr = image_io.load_bgr(p, max_side=1200)
    assert arr is not None
    assert arr.shape == (30, 50, 3)


def test_load_bgr_exif_orientation(tmp_path):
    """EXIF Orientation=6（90度回転）が適用され、縦横が入れ替わること。"""
    p = tmp_path / "回転.jpg"
    img = Image.new("RGB", (80, 40), (0, 128, 255))
    exif = img.getexif()
    exif[274] = 6  # Orientation
    img.save(p, exif=exif)

    arr = image_io.load_bgr(p, max_side=None)
    assert arr is not None
    # 回転後は (h, w) = (80, 40) になる
    assert arr.shape[:2] == (80, 40)


def test_load_bgr_missing_file_returns_none(tmp_path):
    assert image_io.load_bgr(tmp_path / "存在しない.jpg") is None


def test_load_bgr_broken_file_returns_none(tmp_path):
    p = tmp_path / "壊れた.jpg"
    p.write_bytes(b"this is not an image")
    assert image_io.load_bgr(p) is None


def test_load_bgr_grayscale_is_converted(tmp_path):
    """グレースケール画像も 3ch BGR に変換されること。"""
    p = tmp_path / "灰色.png"
    Image.new("L", (20, 20), 128).save(p)
    arr = image_io.load_bgr(p)
    assert arr is not None
    assert arr.shape == (20, 20, 3)


# ------------------------------------------------------------------
# 補助関数
# ------------------------------------------------------------------


def test_to_gray(tmp_path):
    pytest.importorskip("cv2")
    p = _save(tmp_path / "灰変換.png", size=(30, 20))
    arr = image_io.load_bgr(p)
    gray = image_io.to_gray(arr)
    assert gray.shape == (20, 30)
    assert gray.dtype == np.uint8


def test_image_size(tmp_path):
    p = _save(tmp_path / "サイズ.png", size=(123, 45))
    assert image_io.image_size(p) == (123, 45)
    assert image_io.image_size(tmp_path / "無い.png") is None
