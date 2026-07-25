"""顔写真らしさの採点と、最良候補の選択（GUI 非依存）。

身分証明書用の顔写真は「顔が大きく」「中央にあり」「背景が無地」という
特徴を持つ。屋台写真にたまたま人が写り込んだ場合はこの逆になるため、
これらを重み付き和で 0.0〜1.0 に写像し、しきい値で足切りする。
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .constants import (
    AREA_SOFT_EDGE,
    BORDER_RATIO,
    CLOSE_CALL_MARGIN,
    CONTEXT_BASE,
    CONTEXT_WEIGHTS,
    DEFAULT_ACCEPT_THRESHOLD,
    FACE_QUALITY_WEIGHTS,
    MAX_AREA_RATIO,
    MIN_AREA_RATIO,
    PLAINNESS_KNEE,
)
from .models import Candidate, FaceBox


# ------------------------------------------------------------------
# 個別スコア
# ------------------------------------------------------------------


def background_std(bgr: "np.ndarray", border_ratio: float = BORDER_RATIO) -> float:
    """画像の外周リング部分の色ばらつき（標準偏差の平均）を返す。

    証明写真の背景は無地なので 0 に近い値になり、屋台や料理の写真では
    数十の値になる。中央部（＝被写体）は評価に含めない。
    """
    if bgr is None or bgr.size == 0:
        return 0.0
    h, w = bgr.shape[:2]
    border = max(1, int(min(h, w) * border_ratio))
    # 上下左右の帯を連結する（中央を除いたリング）
    top = bgr[:border, :, :].reshape(-1, bgr.shape[2])
    bottom = bgr[h - border :, :, :].reshape(-1, bgr.shape[2])
    left = bgr[border : h - border, :border, :].reshape(-1, bgr.shape[2])
    right = bgr[border : h - border, w - border :, :].reshape(-1, bgr.shape[2])
    ring = np.concatenate([top, bottom, left, right], axis=0)
    if ring.size == 0:
        return 0.0
    return float(ring.astype(np.float32).std(axis=0).mean())


def plainness_score(std: float, knee: float = PLAINNESS_KNEE) -> float:
    """背景ばらつきを「無地らしさ」0.0〜1.0 に写像する。"""
    if knee <= 0:
        return 0.0
    return max(0.0, min(1.0, 1.0 - std / knee))


def area_score(
    face: FaceBox,
    image_shape: Tuple[int, int],
    min_ratio: float = MIN_AREA_RATIO,
    max_ratio: float = MAX_AREA_RATIO,
    soft_edge: float = AREA_SOFT_EDGE,
) -> float:
    """顔の面積比が「証明写真らしい」範囲にあるかを 0.0〜1.0 で返す。

    ``min_ratio``〜``max_ratio`` を満点とし、その外側を ``soft_edge`` の幅で
    なだらかに 0 へ落とす台形の写像。証明写真は顔が大きく写るため上限を
    広く取っている（実測で面積比 0.65 に達する）。
    """
    h, w = image_shape[:2]
    if h <= 0 or w <= 0 or soft_edge <= 0:
        return 0.0
    ratio = face.area / float(h * w)
    if min_ratio <= ratio <= max_ratio:
        return 1.0
    if ratio < min_ratio:
        return max(0.0, min(1.0, 1.0 - (min_ratio - ratio) / soft_edge))
    return max(0.0, min(1.0, 1.0 - (ratio - max_ratio) / soft_edge))


def center_score(face: FaceBox, image_shape: Tuple[int, int]) -> float:
    """顔中心が画像中心にどれだけ近いかを 0.0〜1.0 で返す。"""
    h, w = image_shape[:2]
    if h <= 0 or w <= 0:
        return 0.0
    fcx, fcy = face.center
    dx = (fcx - w / 2.0) / float(w)
    dy = (fcy - h / 2.0) / float(h)
    # 取りうる最大距離（隅）で正規化する
    d = math.hypot(dx, dy) / math.hypot(0.5, 0.5)
    return max(0.0, min(1.0, 1.0 - d))


# ------------------------------------------------------------------
# 総合スコア
# ------------------------------------------------------------------


def face_quality(candidate: Candidate) -> float:
    """顔そのものの良さ（面積・中央度）を 0.0〜1.0 で返す。"""
    return (
        FACE_QUALITY_WEIGHTS.get("area", 0.0) * candidate.area_score
        + FACE_QUALITY_WEIGHTS.get("center", 0.0) * candidate.center_score
    )


def context_bonus(candidate: Candidate) -> float:
    """背景の無地さ・目・正面向きによる加点を 0.0〜0.5 で返す。"""
    eyes = min(max(candidate.eyes_found, 0), 2) / 2.0
    frontal = 1.0 if candidate.is_frontal else 0.0
    return (
        CONTEXT_WEIGHTS.get("plain_bg", 0.0) * candidate.plainness
        + CONTEXT_WEIGHTS.get("eyes", 0.0) * eyes
        + CONTEXT_WEIGHTS.get("frontal", 0.0) * frontal
    )


def score_candidate(
    candidate: Candidate, weights: Optional[Dict[str, float]] = None
) -> float:
    """候補の総合スコアを計算し、``candidate.score`` に書き戻して返す。

    ``顔品質 × (下駄 + 文脈加点)`` の掛け算で求める。単純な重み付き和では
    「背景が無地」というだけで加点が入り、隅の小さな誤検出が採用されて
    しまうため（実測 0.54）、顔品質をゲートとして掛ける形にしている
    （同じケースが 0.08 まで下がる）。

    顔が検出されていない候補は 0.0 とする。
    """
    if candidate.face is None:
        candidate.score = 0.0
        return 0.0

    score = face_quality(candidate) * (CONTEXT_BASE + context_bonus(candidate))
    candidate.score = max(0.0, min(1.0, score))
    return candidate.score


def evaluate_candidate(
    candidate: Candidate,
    bgr: "np.ndarray",
    weights: Optional[Dict[str, float]] = None,
) -> float:
    """画像から各要素スコアを計算して候補に格納し、総合スコアを返す。"""
    if candidate.face is None:
        candidate.score = 0.0
        return 0.0
    shape = bgr.shape[:2]
    candidate.area_score = area_score(candidate.face, shape)
    candidate.center_score = center_score(candidate.face, shape)
    candidate.bg_std = background_std(bgr)
    candidate.plainness = plainness_score(candidate.bg_std)
    return score_candidate(candidate, weights)


# ------------------------------------------------------------------
# 選択
# ------------------------------------------------------------------


def pick_best(
    candidates: Sequence[Candidate],
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    margin: float = CLOSE_CALL_MARGIN,
) -> Tuple[Optional[Candidate], bool, str]:
    """最良候補を選ぶ。

    Returns
    -------
    Tuple[Optional[Candidate], bool, str]
        ``(採用候補, 僅差かどうか, 日本語の説明)``。
        採用できない場合は候補が ``None`` になり、説明に理由が入る。
    """
    with_face: List[Candidate] = [c for c in candidates if c.face is not None]
    if not with_face:
        if not candidates:
            return None, False, "画像がありません。"
        return None, False, "顔を検出できませんでした。手動で選んでください。"

    ranked = sorted(with_face, key=lambda c: c.score, reverse=True)
    best = ranked[0]

    if best.score < accept_threshold:
        return (
            None,
            False,
            f"最高スコア {best.score:.2f} がしきい値 {accept_threshold:.2f} 未満です。",
        )

    close_call = False
    note = f"スコア {best.score:.2f}"
    if len(ranked) >= 2:
        diff = best.score - ranked[1].score
        if diff < margin:
            close_call = True
            note = f"スコア {best.score:.2f}（2位との差 {diff:.2f}・要確認）"
    return best, close_call, note
