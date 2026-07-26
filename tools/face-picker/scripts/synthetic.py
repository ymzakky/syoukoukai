"""テスト・サンプルデータ用の合成画像ジェネレータ。

Haar カスケードは「目の領域が暗く、鼻梁・頬が明るい」という濃淡パターンに
反応する。楕円と点で描いた素朴な顔では反応しないことを実測で確認したため、
ガウシアン分布を重ね合わせて**なだらかな陰影**を作る方式にしている。

このモジュールは tests/ と tools/scripts/generate_sample_data.py の両方から使う。
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter

RGB = Tuple[int, int, int]


# ------------------------------------------------------------------
# 顔
# ------------------------------------------------------------------


def make_face_image(
    size: Tuple[int, int] = (300, 380),
    face_scale: float = 1.0,
    center: Optional[Tuple[float, float]] = None,
    bg_level: int = 235,
    bg_noise: float = 0.0,
    seed: int = 42,
) -> Image.Image:
    """Haar カスケードが検出できる合成の証明写真風画像を返す。

    Parameters
    ----------
    size
        出力サイズ ``(幅, 高さ)``。
    face_scale
        顔の大きさの倍率。1.0 で証明写真相当、小さくすると引きの写真になる。
    center
        顔の中心位置を 0.0〜1.0 の相対座標で指定する。既定は中央やや上。
    bg_level
        背景の明るさ（0〜255）。
    bg_noise
        背景に載せるノイズの強さ。0 で完全な無地、大きいほど雑多な背景。
    """
    w, h = size
    rng = np.random.default_rng(seed)

    img = np.full((h, w), float(bg_level), np.float32)
    if bg_noise > 0:
        img += rng.normal(0.0, bg_noise, (h, w))

    cx = w * (center[0] if center else 0.5)
    cy = h * (center[1] if center else 0.46)
    fw = w * 0.30 * face_scale
    fh = h * 0.34 * face_scale

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    def blob(px: float, py: float, sx: float, sy: float, amp: float) -> np.ndarray:
        return amp * np.exp(
            -(((xx - px) ** 2) / (2 * sx**2) + ((yy - py) ** 2) / (2 * sy**2))
        )

    # 顔の輪郭（明るい楕円）
    face_mask = (((xx - cx) / fw) ** 2 + ((yy - cy) / fh) ** 2) <= 1.0
    img[face_mask] = 185.0

    # 髪際の影 → 額と目のコントラストを作る
    img -= blob(cx, cy - fh * 0.62, fw * 0.95, fh * 0.16, 28)
    # 両目（Haar が最も強く反応する暗部）
    img -= blob(cx - fw * 0.42, cy - fh * 0.18, fw * 0.30, fh * 0.11, 95)
    img -= blob(cx + fw * 0.42, cy - fh * 0.18, fw * 0.30, fh * 0.11, 95)
    # 鼻梁のハイライト
    img += blob(cx, cy + fh * 0.02, fw * 0.16, fh * 0.26, 42)
    # 鼻の下の影
    img -= blob(cx, cy + fh * 0.30, fw * 0.16, fh * 0.09, 30)
    # 口
    img -= blob(cx, cy + fh * 0.52, fw * 0.42, fh * 0.07, 48)
    # 頬のハイライト
    img += blob(cx - fw * 0.55, cy + fh * 0.15, fw * 0.22, fh * 0.25, 20)
    img += blob(cx + fw * 0.55, cy + fh * 0.15, fw * 0.22, fh * 0.25, 20)

    arr = np.clip(img, 0, 255).astype(np.uint8)
    pil = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(1.6))
    return pil.convert("RGB")


# ------------------------------------------------------------------
# 顔以外（屋台・料理写真の代わり）
# ------------------------------------------------------------------


def make_food_image(
    size: Tuple[int, int] = (400, 300), seed: int = 0
) -> Image.Image:
    """顔が写っていない、雑多な背景の写真（屋台・料理の代用）。"""
    w, h = size
    rng = np.random.default_rng(seed)
    arr = rng.integers(40, 230, (h, w, 3), dtype=np.int16)

    # 色の塊をいくつか置いて「料理らしい」ムラを作る
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    for _ in range(6):
        px, py = rng.uniform(0, w), rng.uniform(0, h)
        r = rng.uniform(w * 0.08, w * 0.25)
        color = rng.integers(30, 220, 3)
        mask = ((xx - px) ** 2 + (yy - py) ** 2) <= r**2
        for c in range(3):
            arr[:, :, c] = np.where(mask, color[c], arr[:, :, c])

    pil = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return pil.filter(ImageFilter.GaussianBlur(2.5))


def make_plain_image(
    size: Tuple[int, int] = (300, 380), level: int = 240
) -> Image.Image:
    """顔のない無地画像（背景だけ・空撮りの代用）。"""
    w, h = size
    return Image.new("RGB", (w, h), (level, level, level))
