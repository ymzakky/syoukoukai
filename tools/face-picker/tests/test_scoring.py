"""scoring のテスト（純関数中心・最重要）。"""

from __future__ import annotations

import numpy as np
import pytest

from face_picker import scoring
from face_picker.constants import DEFAULT_ACCEPT_THRESHOLD
from face_picker.models import Candidate, FaceBox


def _cand(score=0.0, **kw):
    c = Candidate(path=kw.pop("path", None) or __import__("pathlib").Path("x.jpg"))
    c.face = kw.pop("face", FaceBox(0, 0, 10, 10))
    c.score = score
    for k, v in kw.items():
        setattr(c, k, v)
    return c


# ------------------------------------------------------------------
# background_std — リング領域だけを見ていること
# ------------------------------------------------------------------


def test_background_std_plain_is_zero():
    img = np.full((100, 100, 3), 200, np.uint8)
    assert scoring.background_std(img) == pytest.approx(0.0)


def test_background_std_noisy_is_large():
    rng = np.random.default_rng(0)
    img = rng.integers(0, 255, (100, 100, 3), dtype=np.uint8)
    assert scoring.background_std(img) > 40.0


def test_background_std_ignores_center():
    """中央だけノイズ・外周は単色 → リングのみ見ているので 0 に近いこと。"""
    img = np.full((200, 200, 3), 210, np.uint8)
    rng = np.random.default_rng(1)
    img[60:140, 60:140] = rng.integers(0, 255, (80, 80, 3), dtype=np.uint8)
    assert scoring.background_std(img) == pytest.approx(0.0, abs=1e-6)


def test_background_std_empty_image():
    assert scoring.background_std(np.zeros((0, 0, 3), np.uint8)) == 0.0


# ------------------------------------------------------------------
# plainness_score
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "std,expected",
    [(0.0, 1.0), (45.0, 0.0), (90.0, 0.0), (22.5, 0.5)],
)
def test_plainness_score(std, expected):
    assert scoring.plainness_score(std) == pytest.approx(expected)


def test_plainness_never_negative():
    assert scoring.plainness_score(1000.0) == 0.0


# ------------------------------------------------------------------
# area_score / center_score
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "side,label",
    [(400, "面積比0.16"), (600, "面積比0.36"), (800, "面積比0.64")],
)
def test_area_score_id_photo_range_is_full(side, label):
    """証明写真としてありうる大きさは満点になること。

    実測で、証明写真の検出枠は面積比 0.60〜0.65 に達する。
    ここが 0 点になっていたために本物の顔写真が棄却されていた。
    """
    face = FaceBox(0, 0, side, side)
    assert scoring.area_score(face, (1000, 1000)) == pytest.approx(1.0), label


def test_area_score_tiny_face_is_zero():
    face = FaceBox(0, 0, 40, 40)  # 面積比 0.0016
    assert scoring.area_score(face, (1000, 1000)) == 0.0


def test_area_score_incidental_face_is_low():
    """屋台写真に写り込んだ程度の顔（面積比 0.06）は低評価。"""
    face = FaceBox(0, 0, 86, 86)  # 400x300 に対して面積比 0.0616
    assert scoring.area_score(face, (300, 400)) < 0.5


def test_area_score_huge_face_is_zero():
    face = FaceBox(0, 0, 950, 950)  # 面積比 0.90
    assert scoring.area_score(face, (1000, 1000)) == 0.0


def test_area_score_is_continuous_at_edges():
    """境界の外側でなだらかに落ちること（不連続な崖にしない）。"""
    just_inside = scoring.area_score(FaceBox(0, 0, 317, 317), (1000, 1000))  # 0.100
    slightly_out = scoring.area_score(FaceBox(0, 0, 280, 280), (1000, 1000))  # 0.078
    assert just_inside == pytest.approx(1.0)
    assert 0.0 < slightly_out < 1.0


def test_center_score_centered_is_one():
    face = FaceBox(450, 450, 100, 100)
    assert scoring.center_score(face, (1000, 1000)) == pytest.approx(1.0)


def test_center_score_corner_is_low():
    face = FaceBox(0, 0, 20, 20)
    assert scoring.center_score(face, (1000, 1000)) < 0.1


def test_scores_handle_zero_size():
    face = FaceBox(0, 0, 10, 10)
    assert scoring.area_score(face, (0, 0)) == 0.0
    assert scoring.center_score(face, (0, 0)) == 0.0


# ------------------------------------------------------------------
# score_candidate — 重みの検算
# ------------------------------------------------------------------


def test_score_candidate_perfect():
    """顔品質 1.0 × (0.50 + 0.50) = 1.0"""
    c = _cand(
        area_score=1.0, center_score=1.0, plainness=1.0, eyes_found=2, is_frontal=True
    )
    assert scoring.score_candidate(c) == pytest.approx(1.0)


def test_score_candidate_zero():
    c = _cand(
        area_score=0.0, center_score=0.0, plainness=0.0, eyes_found=0, is_frontal=False
    )
    assert scoring.score_candidate(c) == pytest.approx(0.0)


def test_weights_are_normalized():
    from face_picker.constants import (
        CONTEXT_BASE,
        CONTEXT_WEIGHTS,
        FACE_QUALITY_WEIGHTS,
    )

    assert sum(FACE_QUALITY_WEIGHTS.values()) == pytest.approx(1.0)
    # 下駄 + 文脈加点の最大値が 1.0 になること（満点が 1.0 に収まる）
    assert CONTEXT_BASE + sum(CONTEXT_WEIGHTS.values()) == pytest.approx(1.0)


def test_score_candidate_without_face_is_zero():
    c = _cand(face=None, area_score=1.0, center_score=1.0, plainness=1.0)
    assert scoring.score_candidate(c) == 0.0


def test_score_candidate_partial():
    """顔品質 1.0 × (0.50 + 0.12 + 0.08) = 0.70"""
    c = _cand(
        area_score=1.0, center_score=1.0, plainness=0.0, eyes_found=2, is_frontal=True
    )
    assert scoring.score_candidate(c) == pytest.approx(0.70)


def test_poor_face_on_plain_background_is_rejected():
    """隅の小さな誤検出が、背景の無地さだけで採用されないこと。

    重み付き和では 0.54（採用相当）になっていたケース。掛け算方式では
    顔品質がゲートになるため大きく下がる。
    """
    c = _cand(
        area_score=0.06,
        center_score=0.13,
        plainness=1.0,
        eyes_found=2,
        is_frontal=True,
    )
    score = scoring.score_candidate(c)
    assert score < 0.15
    assert score < DEFAULT_ACCEPT_THRESHOLD


def test_good_face_on_busy_background_still_accepted():
    """背景が雑多でも、顔がしっかり写っていれば採用されること。"""
    c = _cand(
        area_score=0.69,
        center_score=0.85,
        plainness=0.0,
        eyes_found=2,
        is_frontal=True,
    )
    assert scoring.score_candidate(c) >= DEFAULT_ACCEPT_THRESHOLD


def test_face_quality_gates_the_score():
    """顔品質が 0 なら、文脈が満点でも総合は 0 になること。"""
    c = _cand(
        area_score=0.0, center_score=0.0, plainness=1.0, eyes_found=2, is_frontal=True
    )
    assert scoring.score_candidate(c) == pytest.approx(0.0)


# ------------------------------------------------------------------
# evaluate_candidate（画像込み）
# ------------------------------------------------------------------


def test_evaluate_candidate_id_photo_scores_high():
    """無地背景・中央・適切な大きさの顔 → 高スコアで採用される。"""
    img = np.full((1300, 1000, 3), 235, np.uint8)
    c = Candidate(path=__import__("pathlib").Path("顔写真.jpg"))
    c.face = FaceBox(330, 300, 340, 420)
    c.eyes_found = 2
    c.is_frontal = True
    score = scoring.evaluate_candidate(c, img)
    assert score >= DEFAULT_ACCEPT_THRESHOLD
    # 顔矩形が外周リングにわずかに掛かるため厳密な 1.0 にはならない
    assert c.plainness > 0.95


def test_evaluate_candidate_stall_photo_scores_low():
    """雑多な背景・小さく端に写った顔 → 低スコアで不採用。"""
    rng = np.random.default_rng(3)
    img = rng.integers(0, 255, (750, 1000, 3), dtype=np.uint8)
    c = Candidate(path=__import__("pathlib").Path("屋台.jpg"))
    c.face = FaceBox(700, 90, 90, 110)
    c.eyes_found = 0
    c.is_frontal = True
    score = scoring.evaluate_candidate(c, img)
    assert score < DEFAULT_ACCEPT_THRESHOLD


# ------------------------------------------------------------------
# pick_best
# ------------------------------------------------------------------


def test_pick_best_returns_highest():
    a, b = _cand(0.80), _cand(0.60)
    best, close, _ = scoring.pick_best([b, a])
    assert best is a
    assert close is False


def test_pick_best_below_threshold_returns_none():
    best, close, note = scoring.pick_best([_cand(0.30), _cand(0.20)])
    assert best is None
    assert "しきい値" in note


def test_pick_best_no_faces():
    best, _, note = scoring.pick_best([_cand(0.0, face=None)])
    assert best is None
    assert "顔を検出できません" in note


def test_pick_best_empty_list():
    best, _, note = scoring.pick_best([])
    assert best is None
    assert "画像がありません" in note


def test_pick_best_close_call_flagged():
    """1位と2位が僅差なら close_call が立つこと（誤採用への一次防御）。"""
    best, close, note = scoring.pick_best([_cand(0.72), _cand(0.70)])
    assert best is not None
    assert close is True
    assert "要確認" in note


def test_pick_best_clear_winner_not_close_call():
    best, close, _ = scoring.pick_best([_cand(0.90), _cand(0.50)])
    assert best is not None and close is False


def test_pick_best_single_candidate_not_close_call():
    best, close, _ = scoring.pick_best([_cand(0.90)])
    assert best is not None and close is False


def test_pick_best_custom_threshold():
    """しきい値を上げると採用されなくなること（GUI スライダー相当）。"""
    cands = [_cand(0.50)]
    assert scoring.pick_best(cands, accept_threshold=0.45)[0] is not None
    assert scoring.pick_best(cands, accept_threshold=0.60)[0] is None
