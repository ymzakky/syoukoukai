"""画像の読み込み（GUI 非依存）。

【重要】``cv2.imread`` は使わない。理由は 2 つある。

1. Windows で日本語（非 ASCII）を含むパスを開けず、黙って ``None`` を返す。
   本ツールは事業者名の日本語フォルダを走査するため、これに当たると
   「画像が 1 枚もない」という誤った結果になり、原因の特定も難しい。
2. EXIF の回転情報を無視するため、スマートフォンで撮影した縦写真が
   横向きのまま扱われ、顔検出に失敗する。

そこで Pillow で開いて ``exif_transpose`` を適用してから ndarray に変換する。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple, Union

import numpy as np
from PIL import Image, ImageOps

from .constants import DETECT_MAX_SIDE

PathLike = Union[str, Path]


def load_bgr(
    path: PathLike, max_side: Optional[int] = DETECT_MAX_SIDE
) -> Optional["np.ndarray"]:
    """画像を EXIF 回転済みの BGR ndarray として読み込む。

    Parameters
    ----------
    path
        画像ファイルのパス（日本語を含んでよい）。
    max_side
        長辺がこの値以下になるよう縮小する。``None`` で等倍。
        検出はすべて比率ベースのため、縮小しても判定結果は変わらない。

    Returns
    -------
    Optional[np.ndarray]
        ``(h, w, 3)`` の BGR 配列。読み込みに失敗した場合は ``None``。
    """
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            if max_side is not None and max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.LANCZOS)
            rgb = np.asarray(img)
    except Exception:  # noqa: BLE001 - 破損ファイル等は None を返して続行
        return None

    if rgb.ndim != 3 or rgb.shape[2] != 3:
        return None
    # RGB → BGR。cv2 は非連続配列を受け付けないことがあるため連続化する。
    return np.ascontiguousarray(rgb[:, :, ::-1])


def to_gray(bgr: "np.ndarray") -> "np.ndarray":
    """検出用のグレースケール画像を返す。

    ヒストグラム平坦化はここでは行わない。常に平坦化すると合成顔の検出率が
    下がることを実測したため、平坦化は detector 側で「素の状態で見つからな
    かった場合の再試行」として適用する。
    """
    import cv2  # 遅延 import（cv2 未導入でも他機能を使えるようにするため）

    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def image_size(path: PathLike) -> Optional[Tuple[int, int]]:
    """画像を展開せずに ``(幅, 高さ)`` を返す。取得できない場合は ``None``。"""
    try:
        with Image.open(path) as img:
            return img.size
    except Exception:  # noqa: BLE001
        return None
