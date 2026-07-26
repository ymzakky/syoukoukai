"""フォルダ作成とファイル移動。

【重要】移動はファイル名を変えない（衝突時の連番付与を除く）。元のファイル名は
後工程の face-picker まで持ち越され、「フォルダ名」と「元の名前から抽出した
店舗名」の食い違いを検出する材料になる。ここで名前を潰してはいけない。

移動の結果は ``_振り分け台帳.csv``（ledger.py）へ自動で追記する。どの元ファイルが
どのフォルダへ行ったかを残さないと、誤った振り分けを後から検証できないため。
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Union

from . import ledger
from .models import MatchRow

PathLike = Union[str, Path]

# Windows で使用できないファイル名文字＋制御文字
_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# 進捗コールバック: (current, total, message) -> None
ProgressCallback = Callable[[int, int, str], None]

# キャンセルフラグ: is_set() を持つオブジェクト（threading.Event など）
class _CancelLike:  # pragma: no cover - 型ヒント用
    def is_set(self) -> bool:  # noqa: D401
        ...


def sanitize_folder_name(name: str) -> str:
    """フォルダ名として安全な文字列に整える。"""
    cleaned = _INVALID_CHARS.sub("_", name or "").strip().strip(".")
    return cleaned or "未分類"


def unique_destination(dest_dir: Path, filename: str) -> Path:
    """移動先で同名衝突する場合に連番を付けた一意なパスを返す。"""
    target = dest_dir / filename
    if not target.exists():
        return target
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    i = 1
    while True:
        candidate = dest_dir / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1


def _relative_to(path: Path, base: Path) -> str:
    """``base`` からの相対パスを返す。base 外なら絶対パスの文字列。"""
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def move_files(
    rows: Sequence[MatchRow],
    base_dir: PathLike,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[_CancelLike] = None,
    batch_id: Optional[str] = None,
    write_ledger: bool = True,
) -> dict:
    """確定した行の画像を店舗名フォルダへ移動し、台帳に記録する。

    ファイル名は変更しない（衝突時に ``unique_destination`` が連番を付ける場合
    のみ変わる）。連番が付いたかどうかは台帳の ``renamed_on_collision`` 列で
    後から機械的に判別できる。

    【重要】キャンセル・例外が起きても、済んだ分は必ず台帳に残す（try/finally）。
    記録が無いと「どこまで移動したか」を追えなくなる。undo が無いツールなので
    ここの記録が唯一の手掛かりになる。

    Returns
    -------
    dict
        ``{"moved", "skipped", "failed", "total", "cancelled", "batch_id",
        "ledger_path", "logged"}`` を含むサマリ。
        ``failed`` は ``(ファイルパス, エラーメッセージ)`` のリスト。
    """
    base = Path(base_dir)
    batch = batch_id or ledger.new_batch_id()

    # 移動タスクを平坦化（行, フォルダ名, 元ファイル）。
    # row も持ち回るのは、台帳に照合の状態（曖昧・不明）を残すため。
    tasks: List[tuple] = []
    for row in rows:
        if not row.included:
            continue
        folder = sanitize_folder_name(row.resolved_name)
        for src in row.files:
            tasks.append((row, folder, Path(src)))

    total = len(tasks)
    moved = 0
    skipped = 0
    failed: List[tuple] = []
    cancelled = False
    entries: List[Dict[str, object]] = []
    ledger_path = ""
    logged = 0

    def _log(
        row: MatchRow, folder: str, src: Path, final_name: str, result: str, error: str = ""
    ) -> None:
        entries.append(
            ledger.build_row(
                batch_id=batch,
                original_name=src.name,
                original_path=_relative_to(src, base),
                extracted_name=row.extracted_name,
                master_name=row.best_master or "",
                match_score=row.score,
                match_status=row.status.value,
                resolved_name=row.resolved_name,
                folder_name=folder,
                final_name=final_name,
                result=result,
                error=error,
            )
        )

    try:
        for i, (row, folder, src) in enumerate(tasks, start=1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            try:
                if not src.exists():
                    skipped += 1
                    _log(row, folder, src, "", "skipped", "元のファイルが見つかりません")
                else:
                    dest_dir = base / folder
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    dest = unique_destination(dest_dir, src.name)
                    shutil.move(str(src), str(dest))
                    moved += 1
                    _log(row, folder, src, dest.name, "moved")
            except Exception as exc:  # noqa: BLE001 - 個々の失敗は握って続行
                failed.append((str(src), str(exc)))
                _log(row, folder, src, "", "failed", str(exc))
            if progress_cb is not None:
                progress_cb(i, total, f"{i}/{total} 枚を移動中… （{folder}）")
    finally:
        # キャンセル・例外時も、済んだ分は必ず記録する
        if write_ledger and entries:
            try:
                written = ledger.append_rows(base, entries, batch_id=batch)
                ledger_path = str(written)
                logged = len(entries)
            except Exception as exc:  # noqa: BLE001
                # 台帳が書けなくても移動自体は成功として扱う
                failed.append(
                    (str(ledger.ledger_path(base)), f"台帳の記録に失敗: {exc}")
                )

    return {
        "moved": moved,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "cancelled": cancelled,
        "batch_id": batch,
        "ledger_path": ledger_path,
        "logged": logged,
    }
