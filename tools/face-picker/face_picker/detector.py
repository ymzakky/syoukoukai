"""顔・目の検出（GUI 非依存）。

将来 ``cv2.FaceDetectorYN``（YuNet, DNN）へ差し替えられるよう、
``detect_faces(gray, params) -> List[FaceBox]`` のシグネチャを保つ。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .cascade_loader import (
    CASCADE_EYE,
    CASCADE_FRONTAL_ALT2,
    CASCADE_FRONTAL_DEFAULT,
    CASCADE_PROFILE,
    load_cascade,
    load_optional_cascade,
)
from .constants import MIN_FACE_RATIO
from .models import FaceBox


@dataclass(frozen=True)
class DetectParams:
    """detectMultiScale のパラメータ。"""

    scale_factor: float = 1.1
    min_neighbors: int = 5
    min_size_ratio: float = MIN_FACE_RATIO


def _min_size(gray, ratio: float) -> tuple:
    side = max(20, int(min(gray.shape[:2]) * ratio))
    return (side, side)


def _run(cascade, gray, params: DetectParams) -> List[FaceBox]:
    if cascade is None:
        return []
    found = cascade.detectMultiScale(
        gray,
        scaleFactor=params.scale_factor,
        minNeighbors=params.min_neighbors,
        minSize=_min_size(gray, params.min_size_ratio),
    )
    return [FaceBox(int(x), int(y), int(w), int(h)) for x, y, w, h in found]


def _iou(a: FaceBox, b: FaceBox) -> float:
    """2 つの矩形の IoU（重なり率）を返す。"""
    ax2, ay2 = a.x + a.w, a.y + a.h
    bx2, by2 = b.x + b.w, b.y + b.h
    ix1, iy1 = max(a.x, b.x), max(a.y, b.y)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    if inter == 0:
        return 0.0
    union = a.area + b.area - inter
    return inter / float(union) if union else 0.0


def dedupe_boxes(boxes: List[FaceBox], iou_threshold: float = 0.4) -> List[FaceBox]:
    """重複する矩形を統合する（大きいものを優先して残す）。"""
    kept: List[FaceBox] = []
    for box in sorted(boxes, key=lambda b: b.area, reverse=True):
        if all(_iou(box, k) < iou_threshold for k in kept):
            kept.append(box)
    return kept


# ------------------------------------------------------------------
# 顔検出
# ------------------------------------------------------------------


def detect_faces(
    gray, params: Optional[DetectParams] = None
) -> List[FaceBox]:
    """グレースケール画像から顔矩形の一覧を返す。

    「素のグレースケール → ヒストグラム平坦化」×「default → alt2」の
    最大 4 通りを順に試し、最初に見つかった時点で打ち切る。

    平坦化を後段に回しているのは実測に基づく。平坦化を常に掛けると
    合成顔 5 件中 2 件しか検出できなかったのに対し、素のグレースケールでは
    4 件検出でき、誤検出はいずれも 0 件だった。平坦化は照明が偏った写真に
    効くため捨てずに残し、素の状態で見つからない場合の再試行に使う。

    Raises
    ------
    CascadeUnavailableError
        必須カスケードが読み込めない場合（呼び出し側で日本語表示すること）。
    """
    import cv2

    params = params or DetectParams()
    primary = load_cascade(CASCADE_FRONTAL_DEFAULT)
    secondary = load_optional_cascade(CASCADE_FRONTAL_ALT2)

    for variant in (gray, cv2.equalizeHist(gray)):
        for cascade in (primary, secondary):
            faces = _run(cascade, variant, params)
            if faces:
                return dedupe_boxes(faces)
    return []


def detect_eyes(gray, face: FaceBox) -> int:
    """顔矩形の上半分から目を検出し、その個数（0〜2）を返す。

    正面向きかどうかの補強材料。カスケードが無い場合は 0 を返すだけで、
    例外にはしない（加点が付かないだけで検出自体は成立する）。
    """
    cascade = load_optional_cascade(CASCADE_EYE)
    if cascade is None:
        return 0

    h, w = gray.shape[:2]
    y1 = max(0, face.y)
    y2 = min(h, face.y + int(face.h * 0.6))
    x1 = max(0, face.x)
    x2 = min(w, face.x + face.w)
    if y2 <= y1 or x2 <= x1:
        return 0

    roi = gray[y1:y2, x1:x2]
    side = max(8, int(min(roi.shape[:2]) * 0.15))
    try:
        eyes = cascade.detectMultiScale(
            roi, scaleFactor=1.1, minNeighbors=4, minSize=(side, side)
        )
    except Exception:  # noqa: BLE001
        return 0
    return min(len(eyes), 2)


def is_frontal(gray, face: FaceBox) -> bool:
    """横顔カスケードが同じ領域を強く拾う場合に ``False`` を返す。"""
    cascade = load_optional_cascade(CASCADE_PROFILE)
    if cascade is None:
        return True

    side = max(20, int(min(gray.shape[:2]) * MIN_FACE_RATIO))
    try:
        profiles = cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(side, side)
        )
    except Exception:  # noqa: BLE001
        return True

    for x, y, w, h in profiles:
        if _iou(face, FaceBox(int(x), int(y), int(w), int(h))) >= 0.5:
            return False
    return True
