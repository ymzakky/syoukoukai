"""顔写真を証明写真の比率（縦 4cm × 横 3cm）に切り出す（GUI 非依存）。

リネームの**後**に、リネーム済みの ``顔写真.*`` を対象として実行する。

設計の要点は 3 つある。

1. **座標系の変換**
   ``FaceBox`` は検出時に ``DETECT_MAX_SIDE``（1200px）まで縮小した画像上の
   座標である（image_io.load_bgr）。原寸の写真は 4000px 級になるため、
   検出座標をそのまま使うと**全く違う場所を切り抜く**。``Candidate.source_shape``
   に検出時の ``(高さ, 幅)`` が入っているので、原寸との比で必ず換算する。

2. **顔の中心を基準に、上下は証明写真の作法へ寄せる**
   単純に顔を画像のど真ん中に置くと、頭上の余白が詰まりすぎて顎の下が
   間延びした「証明写真らしくない」絵になる。顔中心をわずかに上寄り
   （``FACE_CENTER_Y``）に置くことで、頭上の余白と胸元のバランスが取れる。
   左右は顔中心をそのまま中央に合わせる。

3. **拡大はしない**
   3:4 の枠が元画像からはみ出す場合は、枠を画像内に収まるまで縮めてから
   位置を調整する。足りない分を引き伸ばして埋めると画質が落ちるうえ、
   実寸 4cm×3cm での印刷品質が下がるため。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from PIL import Image, ImageOps

from .constants import (
    CROP_ASPECT_H,
    CROP_ASPECT_W,
    CROP_JPEG_QUALITY,
    CROP_TARGET_DPI,
    FACE_CENTER_Y,
    FACE_HEIGHT_RATIO,
)
from .models import Candidate, FaceBox, FolderResult

PathLike = Union[str, Path]

ProgressCallback = Callable[[int, int, str], None]


class _CancelLike:  # pragma: no cover - 型ヒント用
    def is_set(self) -> bool:  # noqa: D401
        ...


# 3:4（横:縦）。cm をそのまま比として使う。
ASPECT = CROP_ASPECT_W / CROP_ASPECT_H


# ------------------------------------------------------------------
# 座標変換
# ------------------------------------------------------------------


def scale_face_to_image(
    face: FaceBox,
    source_shape: Optional[Tuple[int, int]],
    image_size: Tuple[int, int],
) -> FaceBox:
    """検出時の座標系にある顔矩形を、原寸画像の座標系へ換算する。

    Parameters
    ----------
    face
        ``image_io.load_bgr`` が縮小した画像上での顔矩形。
    source_shape
        検出に使った画像の ``(高さ, 幅)``。``None`` の場合は換算しない。
    image_size
        原寸画像の ``(幅, 高さ)``（Pillow の ``Image.size`` と同じ並び）。

    Notes
    -----
    これを忘れると、1200px を超える写真（実際の投稿写真はほぼ該当する）で
    顔と無関係な場所を切り抜く。テストで実寸換算を必ず検証すること。
    """
    if source_shape is None:
        return face
    src_h, src_w = source_shape[0], source_shape[1]
    if src_h <= 0 or src_w <= 0:
        return face
    dst_w, dst_h = image_size
    sx = dst_w / float(src_w)
    sy = dst_h / float(src_h)
    return FaceBox(
        x=int(round(face.x * sx)),
        y=int(round(face.y * sy)),
        w=max(1, int(round(face.w * sx))),
        h=max(1, int(round(face.h * sy))),
    )


# ------------------------------------------------------------------
# 切り出し矩形の決定
# ------------------------------------------------------------------


def compute_crop_box(
    image_size: Tuple[int, int],
    face: Optional[FaceBox],
    aspect: float = ASPECT,
    face_height_ratio: float = FACE_HEIGHT_RATIO,
    face_center_y: float = FACE_CENTER_Y,
) -> Tuple[int, int, int, int]:
    """切り出す矩形 ``(left, top, right, bottom)`` を返す。

    顔が与えられない場合は、画像中央から取れる最大の 3:4 矩形を返す
    （顔検出が外れたものを手動選択した場合の受け皿）。

    枠の大きさは「顔の高さが枠の高さの ``face_height_ratio`` を占める」
    ように決める。証明写真の規格（頭頂〜顎が枠の 7〜8 割）に合わせているが、
    Haar の検出枠は顔そのものより広いため、実測に合わせた値にしている。
    """
    img_w, img_h = image_size
    if img_w <= 0 or img_h <= 0:
        return (0, 0, max(img_w, 1), max(img_h, 1))

    # 画像内に収まる最大の 3:4 矩形
    max_h = min(float(img_h), img_w / aspect)
    max_w = max_h * aspect

    if face is None:
        crop_h = max_h
        crop_w = max_w
        cx = img_w / 2.0
        cy = img_h / 2.0
    else:
        # 顔の高さから逆算した枠。規格外に大きく・小さくならないよう max_h で頭打ち。
        crop_h = min(max_h, face.h / face_height_ratio)
        crop_w = crop_h * aspect
        fcx, fcy = face.center
        cx = fcx
        # 顔中心を枠の上寄り（face_center_y）に置く＝頭上に余白を残す
        cy = fcy - crop_h * (face_center_y - 0.5)

    # 画像からはみ出さないよう中心を寄せる（比率は保つ）
    left = cx - crop_w / 2.0
    top = cy - crop_h / 2.0
    left = min(max(left, 0.0), img_w - crop_w)
    top = min(max(top, 0.0), img_h - crop_h)

    l = int(round(left))
    t = int(round(top))
    r = l + int(round(crop_w))
    b = t + int(round(crop_h))
    # 丸めで 1px はみ出す場合に備えて内側へ寄せる
    if r > img_w:
        l -= r - img_w
        r = img_w
    if b > img_h:
        t -= b - img_h
        b = img_h
    return (max(0, l), max(0, t), r, b)


def output_size(crop_w: int, crop_h: int, dpi: int = CROP_TARGET_DPI) -> Tuple[int, int]:
    """保存サイズ ``(幅, 高さ)`` を返す。

    4cm×3cm を ``dpi`` で印刷するのに必要な画素数を上限とし、
    元の切り出しがそれより小さい場合は**拡大しない**（画質が落ちるため）。

    縮小するのは幅・高さの**両方**が上限を超えるときだけにする。片方だけで
    判定すると、3:4 からわずかにずれた入力で縦横の扱いが食い違い、比率が
    崩れることがある（切り出しは常に 3:4 なので通常は起きないが、
    この関数単体で使われた場合の保険）。
    """
    ideal_w = int(round(CROP_ASPECT_W / 2.54 * dpi))
    ideal_h = int(round(CROP_ASPECT_H / 2.54 * dpi))
    if crop_w <= ideal_w and crop_h <= ideal_h:
        return (crop_w, crop_h)
    # 比率を保ったまま上限に収める
    scale = min(ideal_w / float(crop_w), ideal_h / float(crop_h))
    return (max(1, int(round(crop_w * scale))), max(1, int(round(crop_h * scale))))


# ------------------------------------------------------------------
# 1 枚の切り出し
# ------------------------------------------------------------------


def crop_to_id_photo(
    src: PathLike,
    dest: Optional[PathLike] = None,
    face: Optional[FaceBox] = None,
    source_shape: Optional[Tuple[int, int]] = None,
    dpi: int = CROP_TARGET_DPI,
) -> Tuple[int, int]:
    """1 枚を 3:4 に切り出して保存し、保存後の ``(幅, 高さ)`` を返す。

    ``dest`` を省略すると ``src`` を上書きする。EXIF の回転は読み込み時に
    解決するため、出力は常に見たままの向きになる。

    Raises
    ------
    OSError
        画像を開けない・保存できない場合（呼び出し側で握って続行する）。
    """
    src_path = Path(src)
    dest_path = Path(dest) if dest is not None else src_path

    with Image.open(src_path) as img:
        img = ImageOps.exif_transpose(img)
        # 切り出し座標は「EXIF 適用後の見た目」基準なので、この順序を変えないこと
        scaled = (
            scale_face_to_image(face, source_shape, img.size)
            if face is not None
            else None
        )
        box = compute_crop_box(img.size, scaled)
        cropped = img.crop(box)

        out_w, out_h = output_size(cropped.width, cropped.height, dpi=dpi)
        if (out_w, out_h) != (cropped.width, cropped.height):
            cropped = cropped.resize((out_w, out_h), Image.LANCZOS)

        _save(cropped, dest_path, dpi=dpi)
        return (out_w, out_h)


# 拡張子 → Pillow のフォーマット名。
# 一時ファイル（.croptmp）へ書くため拡張子から推測させられず、明示が要る。
_FORMATS: Dict[str, str] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".gif": "GIF",
    ".bmp": "BMP",
    ".webp": "WEBP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
}


def _save(img: "Image.Image", dest: Path, dpi: int) -> None:
    """拡張子に応じて保存する。

    印刷時に 4cm×3cm になるよう DPI をメタデータに書き込む。これが無いと
    受け取った側のソフトが既定 DPI で解釈し、実寸が変わってしまう。
    """
    suffix = dest.suffix.lower()
    fmt = _FORMATS.get(suffix, "JPEG")

    params: Dict[str, object] = {}
    if fmt == "JPEG":
        img = img.convert("RGB")
        params["quality"] = CROP_JPEG_QUALITY
        params["subsampling"] = 0  # 色にじみを抑える（顔写真は肌の階調が要）
    elif fmt == "GIF":
        img = img.convert("P", palette=Image.ADAPTIVE)
    elif img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")

    # 一時ファイルに書いてから差し替える（保存中に落ちても元を壊さない）
    tmp = dest.with_name(dest.name + ".croptmp")
    try:
        try:
            img.save(tmp, format=fmt, dpi=(dpi, dpi), **params)
        except (TypeError, ValueError, OSError):
            # dpi を受け付けない形式（GIF 等）はメタデータ無しで保存する
            img.save(tmp, format=fmt, **params)
        os.replace(str(tmp), str(dest))
    finally:
        # 差し替え前に落ちた場合、中途半端な一時ファイルを残さない
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
