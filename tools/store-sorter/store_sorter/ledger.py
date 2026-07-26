"""追跡台帳（CSV）の追記（GUI 非依存）。

振り分けの結果を対象フォルダ直下の ``_振り分け台帳.csv`` に 1 ファイル 1 行で
追記する。「どの元ファイルがどのフォルダへ行ったか」を後から機械的に検証できる
ようにするのが目的で、このツール自体は台帳を読まない（書くだけ）。

【重要】face-picker の face_picker/ledger.py と同じ作法を保つこと。
2 つのツールは別パッケージ・別 venv・別 exe なので共有モジュールにできない
（PyInstaller の配布物にパッケージ外のファイルが入らない）。file_ops の
unique_destination と同様、意図的な重複実装である。

設計の要点:

1. **Excel でそのまま開ける**
   新規作成時は UTF-8 BOM 付き（``utf-8-sig``）で書く。BOM が無いと Excel が
   Shift_JIS と誤認して日本語が化ける。追記時は BOM 無し（``utf-8``）で開く。

2. **追記であって全書き換えではない**
   journal.py のような一時ファイル＋os.replace は「丸ごと書き直す」用であり、
   台帳には使わない。行単位の追記なら途中で落ちても既存行は壊れない。

3. **台帳の失敗で本処理を失敗させない**
   記録は補助的なものなので、書けなくても移動自体は成功として扱う。
   ただし Excel で開かれてロックされている場合に備え、別名へ退避する。
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Sequence, Union

PathLike = Union[str, Path]

# 台帳のファイル名。対象フォルダ（base）直下に置く。
LEDGER_FILENAME: str = "_振り分け台帳.csv"

# 列の定義。順序がそのまま CSV の列順になる。
#
# 【重要】列を増やすときは必ず末尾に足すこと。途中に挿入すると、
# 既に書かれた行と列がずれて過去の台帳が読めなくなる。
COLUMNS: List[str] = [
    "timestamp",  # 記録時刻（ISO8601 秒精度）
    "batch_id",  # 実行単位の ID
    "tool",  # 記録したツール名
    "original_name",  # ★移動前のファイル名
    "original_path",  # 移動前の場所（base からの相対）
    "extracted_name",  # ファイル名から抽出した店舗名
    "master_name",  # マスターの照合結果（1 位）
    "match_score",  # 照合スコア
    "match_status",  # 確定済み / 曖昧 / 不明
    "resolved_name",  # ユーザーが確定した名前
    "folder_name",  # ★実際のフォルダ名（face-picker 台帳との結合キー）
    "final_name",  # 移動後のファイル名
    "renamed_on_collision",  # 衝突連番で改名されたか
    "result",  # moved / skipped / failed
    "error",  # 失敗時のメッセージ
]

TOOL_NAME: str = "store-sorter"


def new_batch_id() -> str:
    """実行単位の ID を作る（face-picker の rename_ops と同じ形式）。"""
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def now_stamp() -> str:
    """記録時刻の文字列を返す。"""
    return datetime.now().isoformat(timespec="seconds")


def ledger_path(base: PathLike, filename: str = LEDGER_FILENAME) -> Path:
    """台帳ファイルのパスを返す。"""
    return Path(base) / filename


def _fallback_path(path: Path, batch_id: str) -> Path:
    """台帳が書けない場合の退避先を返す（``_振り分け台帳_<batch_id>.csv``）。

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

    Parameters
    ----------
    base
        台帳を置くフォルダ。
    rows
        書き込む行。``columns`` に無いキーは無視される。
    batch_id
        退避先の名前に使う。省略時は時刻から作る。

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
    original_name: str,
    original_path: str,
    extracted_name: str,
    master_name: str,
    match_score: float,
    match_status: str,
    resolved_name: str,
    folder_name: str,
    final_name: str,
    result: str,
    error: str = "",
) -> Dict[str, object]:
    """台帳 1 行を組み立てる。

    ``renamed_on_collision`` は衝突連番で名前が変わったかどうか。移動後の名前が
    元の名前と違えば真になる（``unique_destination`` が付けた連番の検出）。
    """
    renamed = bool(final_name) and final_name != original_name
    return {
        "timestamp": now_stamp(),
        "batch_id": batch_id,
        "tool": TOOL_NAME,
        "original_name": original_name,
        "original_path": original_path,
        "extracted_name": extracted_name,
        "master_name": master_name,
        "match_score": f"{match_score:.3f}",
        "match_status": match_status,
        "resolved_name": resolved_name,
        "folder_name": folder_name,
        "final_name": final_name,
        "renamed_on_collision": "TRUE" if renamed else "FALSE",
        "result": result,
        "error": error,
    }
