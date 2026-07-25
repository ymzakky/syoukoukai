"""cropping のテスト。

【ゲート】ここで守るのは 2 点。
1. 仕上がりが必ず 3:4（縦 4cm × 横 3cm）であること。
2. 検出座標→原寸座標の換算が正しいこと。これを間違えると、1200px を超える
   実写真（投稿写真はほぼ該当）で顔と無関係な場所を切り抜く。
"""

from __future__ import annotations

import pytest
from PIL import Image

from face_picker import cropping
from face_picker.constants import CROP_ASPECT_H, CROP_ASPECT_W
from face_picker.models import FaceBox

ASPECT = CROP_ASPECT_W / CROP_ASPECT_H  # 0.75


def _img(path, size=(1200, 1600), color=(200, 180, 170)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _ratio(box):
    left, top, right, bottom = box
    return (right - left) / float(bottom - top)


# ------------------------------------------------------------------
# 比率
# ------------------------------------------------------------------


def test_crop_box_is_3_to_4():
    box = cropping.compute_crop_box((1200, 1600), FaceBox(500, 400, 200, 200))
    assert _ratio(box) == pytest.approx(ASPECT, abs=0.01)


def test_crop_box_without_face_is_3_to_4():
    """顔が無い場合（手動選択の受け皿）でも比率は保つ。"""
    box = cropping.compute_crop_box((1200, 1600), None)
    assert _ratio(box) == pytest.approx(ASPECT, abs=0.01)


@pytest.mark.parametrize(
    "size",
    [(1200, 1600), (1600, 1200), (800, 800), (2000, 600), (600, 2000)],
)
def test_crop_box_ratio_for_various_shapes(size):
    """横長・縦長・正方形のいずれでも 3:4 になること。"""
    face = FaceBox(int(size[0] * 0.4), int(size[1] * 0.3), 100, 100)
    box = cropping.compute_crop_box(size, face)
    assert _ratio(box) == pytest.approx(ASPECT, abs=0.02)


def test_crop_box_stays_inside_image():
    """枠が画像からはみ出さないこと。"""
    size = (1200, 1600)
    for face in [
        FaceBox(0, 0, 200, 200),  # 左上隅
        FaceBox(1000, 1400, 200, 200),  # 右下隅
        FaceBox(600, 0, 300, 300),  # 上端中央
    ]:
        left, top, right, bottom = cropping.compute_crop_box(size, face)
        assert 0 <= left < right <= size[0]
        assert 0 <= top < bottom <= size[1]


# ------------------------------------------------------------------
# センタリング
# ------------------------------------------------------------------


def test_face_is_horizontally_centered():
    """顔が中央にない写真でも、切り出し後は顔が横方向の中央に来ること。"""
    size = (1600, 1600)
    face = FaceBox(300, 700, 200, 200)  # 左寄りの顔
    left, top, right, bottom = cropping.compute_crop_box(size, face)

    face_cx = face.center[0]
    crop_cx = (left + right) / 2.0
    assert abs(face_cx - crop_cx) < (right - left) * 0.02


def test_face_sits_in_upper_half_vertically():
    """顔は枠のやや上（頭上に余白）に置かれること。"""
    size = (1600, 1600)
    face = FaceBox(700, 700, 200, 200)
    left, top, right, bottom = cropping.compute_crop_box(size, face)

    rel = (face.center[1] - top) / float(bottom - top)
    assert 0.35 < rel < 0.5, f"顔の縦位置が想定外: {rel:.2f}"


def test_edge_face_shifts_box_without_breaking_ratio():
    """端に寄った顔では中央に置けないが、比率は必ず保つこと。"""
    size = (1200, 1600)
    box = cropping.compute_crop_box(size, FaceBox(0, 0, 300, 300))
    assert box[0] == 0  # 左端に張り付く
    assert _ratio(box) == pytest.approx(ASPECT, abs=0.01)


# ------------------------------------------------------------------
# 座標換算（最重要）
# ------------------------------------------------------------------


def test_scale_face_to_image_upscales():
    """検出画像 1200px → 原寸 4000px の換算。"""
    face = FaceBox(300, 400, 200, 200)  # 1200x1600 の検出画像上
    scaled = cropping.scale_face_to_image(face, (1600, 1200), (3000, 4000))
    assert scaled.x == 750  # 300 * 2.5
    assert scaled.y == 1000  # 400 * 2.5
    assert scaled.w == 500
    assert scaled.h == 500


def test_scale_face_to_image_noop_without_shape():
    face = FaceBox(10, 20, 30, 40)
    assert cropping.scale_face_to_image(face, None, (100, 100)) == face


def test_crop_uses_scaled_coordinates(tmp_path):
    """原寸画像に対し、検出座標をそのまま使っていないこと。

    検出時は 1200x1600 に縮小され、原寸は 3000x4000。顔は原寸で右下寄りに
    あるため、換算を忘れると左上を切り抜いてしまう。
    """
    src = _img(tmp_path / "顔写真.jpg", size=(3000, 4000))
    # 検出画像（1200x1600）上での右下寄りの顔
    face = FaceBox(700, 900, 200, 200)

    box = cropping.compute_crop_box(
        (3000, 4000),
        cropping.scale_face_to_image(face, (1600, 1200), (3000, 4000)),
    )
    # 原寸換算では顔中心は (2000, 2500) 付近 → 枠もその周辺に来る
    assert box[0] > 1000, "換算されず左上を切り抜いている"
    assert box[1] > 1000


# ------------------------------------------------------------------
# 保存
# ------------------------------------------------------------------


def test_crop_to_id_photo_writes_3_to_4(tmp_path):
    src = _img(tmp_path / "事業者" / "顔写真.jpg", size=(1200, 1600))
    w, h = cropping.crop_to_id_photo(src, face=FaceBox(500, 500, 300, 300))

    assert w / float(h) == pytest.approx(ASPECT, abs=0.01)
    with Image.open(src) as out:
        assert out.size == (w, h)
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


def test_crop_writes_dpi_for_physical_size(tmp_path):
    """4cm×3cm で印刷されるよう DPI が記録されること。"""
    src = _img(tmp_path / "顔写真.jpg", size=(2000, 2600))
    cropping.crop_to_id_photo(src, face=FaceBox(800, 800, 500, 500))
    with Image.open(src) as out:
        dpi = out.info.get("dpi")
        assert dpi is not None
        # 実寸 = 画素数 / dpi * 2.54 cm
        cm_w = out.width / float(dpi[0]) * 2.54
        cm_h = out.height / float(dpi[1]) * 2.54
        assert cm_w == pytest.approx(3.0, abs=0.05)
        assert cm_h == pytest.approx(4.0, abs=0.05)


def test_crop_does_not_upscale(tmp_path):
    """元が小さい場合に引き伸ばさないこと（画質を落とさない）。"""
    src = _img(tmp_path / "顔写真.jpg", size=(150, 200))
    w, h = cropping.crop_to_id_photo(src, face=FaceBox(50, 60, 50, 50))
    assert w <= 150 and h <= 200


def test_output_size_caps_at_300dpi():
    """大きい切り出しは 354x472（4cm×3cm @300dpi）に収まること。"""
    assert cropping.output_size(3000, 4000) == (354, 472)


def test_output_size_keeps_small_crop():
    assert cropping.output_size(200, 267) == (200, 267)


def test_output_size_keeps_ratio_when_one_side_exceeds():
    """片側だけ上限を超える入力でも比率を保つこと。"""
    w, h = cropping.output_size(1000, 300)
    assert w / float(h) == pytest.approx(1000 / 300.0, rel=0.02)
    assert w <= 354 or h <= 472


def test_crop_to_separate_destination(tmp_path):
    src = _img(tmp_path / "元.jpg", size=(1200, 1600))
    dest = tmp_path / "出力.jpg"
    cropping.crop_to_id_photo(src, dest=dest, face=FaceBox(500, 500, 300, 300))

    assert dest.exists()
    with Image.open(src) as original:
        assert original.size == (1200, 1600), "元ファイルが書き換えられている"


def test_crop_png_keeps_format(tmp_path):
    src = _img(tmp_path / "顔写真.png", size=(1200, 1600))
    cropping.crop_to_id_photo(src, face=FaceBox(500, 500, 300, 300))
    with Image.open(src) as out:
        assert out.format == "PNG"
        assert out.width / float(out.height) == pytest.approx(ASPECT, abs=0.01)


def test_crop_without_face_uses_center(tmp_path):
    """顔情報が無くても中央基準で切り出せること。"""
    src = _img(tmp_path / "顔写真.jpg", size=(1600, 1200))
    w, h = cropping.crop_to_id_photo(src, face=None)
    assert w / float(h) == pytest.approx(ASPECT, abs=0.01)


def test_crop_leaves_no_temp_file(tmp_path):
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真.jpg", size=(1200, 1600))
    cropping.crop_to_id_photo(src, face=FaceBox(500, 500, 300, 300))
    assert list(folder.iterdir()) == [src]
