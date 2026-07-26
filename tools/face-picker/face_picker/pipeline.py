"""フォルダ解析パイプライン（GUI 非依存）。

重い処理（画像デコード・顔検出）はここに閉じ込め、GUI からはワーカースレッド
経由で呼ぶ。進捗通知とキャンセルは store-sorter の file_ops と同じ形で扱う。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Sequence, Union

from . import detector, folder_scanner, image_io, scoring, verify
from .constants import DEFAULT_ACCEPT_THRESHOLD, CLOSE_CALL_MARGIN
from .models import Candidate, FolderResult, FolderStatus

PathLike = Union[str, Path]

# 進捗コールバック: (current, total, message) -> None
ProgressCallback = Callable[[int, int, str], None]


class _CancelLike:  # pragma: no cover - 型ヒント用
    def is_set(self) -> bool:  # noqa: D401
        ...


# ------------------------------------------------------------------
# 1 画像の評価
# ------------------------------------------------------------------


def analyze_image(path: Path) -> Candidate:
    """1 画像を解析して候補を返す。

    顔が複数写っている場合は、最もスコアの高い顔だけを採用する。
    読み込みや検出に失敗しても例外にせず、``error`` を設定して返す
    （1 枚の失敗で全体を止めない）。
    """
    candidate = Candidate(path=path)

    bgr = image_io.load_bgr(path)
    if bgr is None:
        candidate.error = "画像を読み込めませんでした"
        return candidate

    try:
        gray = image_io.to_gray(bgr)
        faces = detector.detect_faces(gray)
    except Exception as exc:  # noqa: BLE001 - カスケード欠落等は上位で通知済み
        candidate.error = str(exc)
        return candidate

    if not faces:
        return candidate

    # 顔ごとにスコアを出し、最良の 1 つを候補として残す
    best_score = -1.0
    for face in faces:
        probe = Candidate(path=path, face=face, source_shape=bgr.shape[:2])
        probe.eyes_found = detector.detect_eyes(gray, face)
        probe.is_frontal = detector.is_frontal(gray, face)
        score = scoring.evaluate_candidate(probe, bgr)
        if score > best_score:
            best_score = score
            candidate = probe
    return candidate


# ------------------------------------------------------------------
# 1 フォルダの解析
# ------------------------------------------------------------------


def analyze_folder(
    folder: PathLike,
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    margin: float = CLOSE_CALL_MARGIN,
    skip_done: bool = True,
) -> FolderResult:
    """1 事業者フォルダを解析して結果を返す。"""
    folder_path = Path(folder)
    images = folder_scanner.list_images(folder_path)
    result = FolderResult(folder=folder_path, images=images)

    if not images:
        result.status = FolderStatus.EMPTY
        result.note = "画像がありません。"
        return result

    done = folder_scanner.existing_target(folder_path)
    if skip_done and done is not None:
        result.status = FolderStatus.DONE
        result.chosen = done
        result.auto_chosen = done
        result.note = f"既に「{done.name}」があります。"
        # 元の名前がフォルダ名と食い違っていれば、その場で気付けるようにする
        # （前工程の振り分けミスは、ここでしか見つけようがない）
        warning = verify.check_folder_consistency(folder_path)
        if warning:
            result.note = f"{result.note} {warning}"
        return result

    result.candidates = [analyze_image(p) for p in images]
    return finalize(result, accept_threshold=accept_threshold, margin=margin)


def finalize(
    result: FolderResult,
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    margin: float = CLOSE_CALL_MARGIN,
) -> FolderResult:
    """候補一覧から採否を決め、``FolderResult`` を更新して返す。

    検出をやり直さずしきい値だけ変えて再判定する用途にも使う。
    """
    if result.status is FolderStatus.DONE or result.status is FolderStatus.EMPTY:
        return result

    best, close_call, note = scoring.pick_best(
        result.candidates, accept_threshold=accept_threshold, margin=margin
    )
    result.close_call = close_call
    result.note = note
    if best is None:
        result.status = FolderStatus.UNRESOLVED
        result.auto_chosen = None
        result.chosen = None
    else:
        result.status = FolderStatus.AUTO
        result.auto_chosen = best.path
        result.chosen = best.path
    result.overridden = False
    return result


# ------------------------------------------------------------------
# 全フォルダの解析
# ------------------------------------------------------------------


def analyze_all(
    base: PathLike,
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    margin: float = CLOSE_CALL_MARGIN,
    skip_done: bool = True,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[_CancelLike] = None,
) -> List[FolderResult]:
    """``base`` 直下の全フォルダを解析する。

    キャンセルされた場合も、それまでに解析できた結果は破棄せずに返す。
    """
    folders = folder_scanner.list_business_folders(base)
    total = len(folders)
    results: List[FolderResult] = []

    for i, folder in enumerate(folders, start=1):
        if cancel_event is not None and cancel_event.is_set():
            break
        results.append(
            analyze_folder(
                folder,
                accept_threshold=accept_threshold,
                margin=margin,
                skip_done=skip_done,
            )
        )
        if progress_cb is not None:
            progress_cb(i, total, f"{i}/{total} フォルダを解析中… （{folder.name}）")
    return results


def rescore_all(
    results: Sequence[FolderResult],
    accept_threshold: float = DEFAULT_ACCEPT_THRESHOLD,
    margin: float = CLOSE_CALL_MARGIN,
) -> List[FolderResult]:
    """検出済みの候補を使い、しきい値だけ変えて再判定する（再検出しない）。

    ユーザーが手動で選び直した行（``overridden``）は尊重して上書きしない。
    """
    out: List[FolderResult] = []
    for result in results:
        if result.overridden:
            out.append(result)
            continue
        out.append(finalize(result, accept_threshold=accept_threshold, margin=margin))
    return out


def count_by_status(results: Sequence[FolderResult]) -> dict:
    """ステータスごとの件数を返す（GUI のサマリ表示用）。"""
    counts = {status: 0 for status in FolderStatus}
    for result in results:
        counts[result.status] += 1
    return counts
