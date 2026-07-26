"""追跡台帳（CSV）の追記（GUI 非依存）。

リネーム・取り消し・差込用まとめの結果を、対象フォルダ直下の
``_顔写真台帳.csv`` に 1 イベント 1 行で追記する。

【重要】``_顔写真リネーム履歴.json``（journal.py）とは役割が違う。
履歴 JSON は undo のための作業状態で、**取り消しが全件成功するとバッチごと
削除される**（rename_ops.undo_batch）。つまり元のファイル名がそこから消える。
台帳は消さない追記専用の記録で、取り消したという事実も ``event=undo`` の行
として残す。「元のファイル名を最後まで残す」のはこちらの責務。

【重要】store-sorter の store_sorter/ledger.py と同じ作法を保つこと。
2 つのツールは別パッケージ・別 venv・別 exe なので共有モジュールにできない
（PyInstaller の配布物にパッケージ外のファイルが入らない）。rename_ops の
unique_destination と同様、意図的な重複実装である。

設計の要点:

1. **Excel でそのまま開ける**
   新規作成時は UTF-8 BOM 付き（``utf-8-sig``）で書く。BOM が無いと Excel が
   Shift_JIS と誤認して日本語が化ける。追記時は BOM 無し（``utf-8``）で開く。

2. **追記であって全書き換えではない**
   journal.py の一時ファイル＋os.replace は「丸ごと書き直す」用であり、
   台帳には使わない。行単位の追記なら途中で落ちても既存行は壊れない。

3. **台帳の失敗で本処理を失敗させない**
   記録は補助的なものなので、書けなくてもリネーム自体は成功として扱う。
   ただし Excel で開かれてロックされている場合に備え、別名へ退避する。
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Sequence, Union

from .constants import LEDGER_FILENAME

PathLike = Union[str, Path]

# 列の定義。順序がそのまま CSV の列順になる。
#
# 【重要】列を増やすときは必ず末尾に足すこと。途中に挿入すると、
# 既に書かれた行と列がずれて過去の台帳が読めなくなる。
COLUMNS: List[str] = [
    "timestamp",  # 記録時刻（ISO8601 秒精度）
    "batch_id",  # 実行単位の ID（履歴 JSON の batch_id と対応）
    "tool",  # 記録したツール名
    "event",  # rename / undo / collect
    "folder_name",  # ★事業者フォルダ名（store-sorter 台帳との結合キー）
    "original_name",  # ★リネーム前のファイル名（切り詰め前のフル名）
    "renamed_name",  # リネーム後のファイル名
    "embedded_stem",  # ファイル名に実際に埋め込んだ stem（切り詰め後）
    "truncated",  # 元の名前が切り詰められたか
    "cropped",  # トリミングしたか
    "backup_name",  # トリミング前の原本の退避先
    "collect_name",  # 差込用まとめの出力名（event=collect のみ）
    "source_name",  # 差込用まとめの入力名（event=collect のみ）
    "result",  # ok / skipped / failed
    "error",  # 失敗時のメッセージ
]

TOOL_NAME: str = "face-picker"

# event 列の値
EVENT_RENAME: str = "rename"
EVENT_UNDO: str = "undo"
EVENT_COLLECT: str = "collect"


def new_batch_id() -> str:
    """実行単位の ID を作る（rename_ops._new_batch_id と同じ形式）。"""
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def now_stamp() -> str:
    """記録時刻の文字列を返す。"""
    return datetime.now().isoformat(timespec="seconds")


def ledger_path(base: PathLike, filename: str = LEDGER_FILENAME) -> Path:
    """台帳ファイルのパスを返す。"""
    return Path(base) / filename


def _fallback_path(path: Path, batch_id: str) -> Path:
    """台帳が書けない場合の退避先を返す（``_顔写真台帳_<batch_id>.csv``）。

    Excel で台帳を開いたまま実行すると Windows がファイルを排他ロックするため、
    追記が PermissionError になる。現場では確実に起きるので、黙って失敗させず
    別名で残す。
    """
    return path.with_name(f"{path.stem}_{batch_id}{path.suffix}")


def append_rows(
    base: PathLike,
    rows: Sequence[Dict[str, object]],
    filename: str = LEDGER_FILENAME,
    batch_id: str = "",
    columns: Sequence[str] = COLUMNS,
) -> Path:
    """台帳へ行を追記し、実際に書き込んだパスを返す。

    ファイルが無い（またはサイズ 0）の場合のみ、BOM 付きでヘッダを書く。
    既存ファイルへの追記は BOM 無しで開く（ヘッダも書かない）。

    Raises
    ------
    OSError
        退避先にも書けなかった場合。呼び出し側で握って ``failed`` に積むこと。
    """
    if not rows:
        return ledger_path(base, filename)

    path = ledger_path(base, filename)
    path.parent.mkdir(parents=True, exist_ok=True)

    try:
        return _write(path, rows, columns)
    except OSError:
        # Excel で開かれている等で書けない場合は別名に残す（記録を失わない）
        fallback = _fallback_path(path, batch_id or new_batch_id())
        return _write(fallback, rows, columns)


def _write(
    path: Path, rows: Sequence[Dict[str, object]], columns: Sequence[str]
) -> Path:
    """1 回の open で全行を書き切る（部分書き込みの窓を最小にする）。"""
    is_new = not path.exists() or path.stat().st_size == 0
    # 新規のみ BOM 付き。追記に BOM を混ぜると行頭に ﻿ が紛れ込む。
    encoding = "utf-8-sig" if is_new else "utf-8"
    # newline="" は csv モジュールの要件（Windows で \r\r\n になるのを防ぐ）
    with path.open("a", encoding=encoding, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(columns), extrasaction="ignore")
        if is_new:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)
        f.flush()
    return path


def read_rows(
    base: PathLike, filename: str = LEDGER_FILENAME
) -> List[Dict[str, str]]:
    """台帳を読み込む（検証用）。無い・壊れている場合は空リストを返す。"""
    path = ledger_path(base, filename)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return [dict(r) for r in csv.DictReader(f)]
    except Exception:  # noqa: BLE001 - 不在・破損とも空扱い
        return []


def build_row(
    *,
    batch_id: str,
    event: str,
    folder_name: str,
    original_name: str = "",
    renamed_name: str = "",
    embedded_stem: str = "",
    truncated: bool = False,
    cropped: bool = False,
    backup_name: str = "",
    collect_name: str = "",
    source_name: str = "",
    result: str = "ok",
    error: str = "",
) -> Dict[str, object]:
    """台帳 1 行を組み立てる。"""
    return {
        "timestamp": now_stamp(),
        "batch_id": batch_id,
        "tool": TOOL_NAME,
        "event": event,
        "folder_name": folder_name,
        "original_name": original_name,
        "renamed_name": renamed_name,
        "embedded_stem": embedded_stem,
        "truncated": "TRUE" if truncated else "FALSE",
        "cropped": "TRUE" if cropped else "FALSE",
        "backup_name": backup_name,
        "collect_name": collect_name,
        "source_name": source_name,
        "result": result,
        "error": error,
    }
