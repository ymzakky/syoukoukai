"""サムネイル生成と LRU キャッシュ（Pillow）。

PIL の Image 生成はワーカースレッドから呼んでよいが、``ImageTk.PhotoImage`` は
Tk のメインスレッドから生成する必要がある。本モジュールは PIL.Image までを担当し、
PhotoImage 化は GUI 側（メインスレッド）で行う。

store-sorter の thumbnails.py がベース。顔の判別には 96px では小さいため
既定サイズを 140px に上げ、顔検出枠を描く機能を追加している。
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageOps

from .models import FaceBox

PathLike = Union[str, Path]

THUMB_SIZE: Tuple[int, int] = (140, 140)


class ThumbnailCache:
    """パス → PIL.Image の LRU キャッシュ。"""

    def __init__(
        self, size: Tuple[int, int] = THUMB_SIZE, max_items: int = 600
    ) -> None:
        self.size = size
        self.max_items = max_items
        self._cache: "OrderedDict[str, Optional[Image.Image]]" = OrderedDict()

    def get(self, path: PathLike) -> Optional[Image.Image]:
        """サムネイル PIL.Image を返す。読み込み失敗時は None。"""
        key = str(path)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        image = self._load(path)
        self._cache[key] = image
        if len(self._cache) > self.max_items:
            self._cache.popitem(last=False)
        return image

    def _load(self, path: PathLike) -> Optional[Image.Image]:
        try:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(self.size)
                return img.convert("RGB")
        except Exception:  # noqa: BLE001
            return None

    def clear(self) -> None:
        self._cache.clear()


def load_preview(
    path: PathLike, max_size: Tuple[int, int] = (800, 800)
) -> Optional[Image.Image]:
    """拡大プレビュー用に、指定サイズに収まる PIL.Image を返す。"""
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail(max_size)
            return img.convert("RGB")
    except Exception:  # noqa: BLE001
        return None


def draw_face_box(
    image: Image.Image,
    face: FaceBox,
    source_shape: Tuple[int, int],
    color: str = "#00a152",
    width: int = 3,
) -> Image.Image:
    """サムネイル上に顔検出枠を描いたコピーを返す（元画像は変更しない）。

    ``face`` は検出時の縮小画像上の座標なので、``source_shape``（その画像の
    ``(高さ, 幅)``）との比率でサムネイル座標へ変換する。

    「なぜこの写真が選ばれたか」が一目で分かると、誤検出の発見が早くなる。
    """
    src_h, src_w = source_shape[:2]
    if src_h <= 0 or src_w <= 0:
        return image

    out = image.copy()
    sx = out.width / float(src_w)
    sy = out.height / float(src_h)
    x1 = max(0, int(face.x * sx))
    y1 = max(0, int(face.y * sy))
    x2 = min(out.width - 1, int((face.x + face.w) * sx))
    y2 = min(out.height - 1, int((face.y + face.h) * sy))
    if x2 <= x1 or y2 <= y1:
        return out

    draw = ImageDraw.Draw(out)
    draw.rectangle([x1, y1, x2, y2], outline=color, width=width)
    return out
