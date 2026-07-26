"""振り分けと顔写真の整合性を検査する（2 ツール横断）。

store-sorter と face-picker を両方通したあとに実行し、
「写真が別の店のフォルダに入っていないか」を機械的に洗い出す。

    python tools/scripts/verify_ledger.py <対象フォルダ>

検査は 2 通りある。

``--from-files``（既定）
    ファイルシステムだけを見る。リネーム後の名前に元のファイル名が
    残っている（``顔写真_<元の名前>.jpg``）ので、台帳が無くても・消えていても
    独立に検証できる。**これがこの仕組みの本質的な価値**。

``--from-ledger``
    2 つの台帳（``_振り分け台帳.csv`` / ``_顔写真台帳.csv``）を突き合わせる。
    曖昧な照合をした箇所や、切り詰めが起きた箇所まで拾える。

異常が 1 件でもあれば終了コード 1 を返すので、バッチからも使える。

GUI に載せていないのは、2 ツールの成果物をまたぐ検査で、実行タイミングが
「両方終わったあと」であり、どちらの画面に置いても片手落ちになるため。
なお 1 フォルダ単位の同じ検査は face-picker の解析時にも走り、
画面上に警告として出る（face_picker/verify.py）。
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

# face-picker のモジュールを借りる（判定規則を 1 か所に保つため）。
# generate_sample_data.py と同じ作法。
TOOLS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS_DIR / "face-picker"))

from face_picker import folder_scanner, ledger, verify  # noqa: E402
from face_picker.master_check import (  # noqa: E402
    guess_name_column,
    headers,
    normalize,
    read_master_names,
)

SORTER_LEDGER = "_振り分け台帳.csv"
RESULT_FILENAME = "_検証結果.csv"

RESULT_COLUMNS = [
    "code",
    "severity",
    "folder_name",
    "detail",
    "hint",
]


class Issue(NamedTuple):
    """検出した問題 1 件。"""

    code: str
    severity: str  # error / warning / info
    folder_name: str
    detail: str
    hint: str = ""


# ------------------------------------------------------------------
# ファイルシステムだけを見る検査
# ------------------------------------------------------------------


def check_from_files(base: Path) -> List[Issue]:
    """フォルダを走査して、名前の食い違いと未処理を洗い出す。"""
    issues: List[Issue] = []

    # E1: 写真が別の店のフォルダに入っている（主目的）
    for m in verify.scan_mismatches(base):
        issues.append(
            Issue(
                code="E1",
                severity="error",
                folder_name=m.folder_name,
                detail=(
                    f"元の名前「{m.original_stem}」から抽出した店舗名"
                    f"「{m.extracted_name}」がフォルダ名と一致しません"
                ),
                hint="振り分けが誤っている可能性があります。写真を確認してください。",
            )
        )

    folders = folder_scanner.list_business_folders(base)
    collect_dir = base / "差込用顔写真"
    collected = (
        {p.stem for p in collect_dir.iterdir() if p.is_file()}
        if collect_dir.is_dir()
        else set()
    )

    for folder in folders:
        target = folder_scanner.existing_target(folder)
        if target is None:
            issues.append(
                Issue(
                    code="E6",
                    severity="warning",
                    folder_name=folder.name,
                    detail="顔写真が選ばれていません（未処理）",
                    hint="顔写真ピッカーで解析・リネームしてください。",
                )
            )
            continue

        if not folder_scanner.original_stem_from_target(target):
            issues.append(
                Issue(
                    code="I1",
                    severity="info",
                    folder_name=folder.name,
                    detail=f"「{target.name}」は旧形式のため元の名前を追えません",
                    hint="このフォルダは検査の対象外です（既存データ）。",
                )
            )

        # E7: まとめ漏れ
        if collected and folder.name not in collected:
            issues.append(
                Issue(
                    code="E7",
                    severity="warning",
                    folder_name=folder.name,
                    detail="差込用顔写真にまとめられていません",
                    hint="「差込用にまとめる」を実行してください。",
                )
            )

    return issues


# ------------------------------------------------------------------
# 台帳を突き合わせる検査
# ------------------------------------------------------------------


def _read_sorter_ledger(base: Path) -> List[Dict[str, str]]:
    path = base / SORTER_LEDGER
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return [dict(r) for r in csv.DictReader(f)]
    except Exception:  # noqa: BLE001 - 不在・破損とも空扱い
        return []


def check_from_ledger(base: Path, master_names: Optional[List[str]]) -> List[Issue]:
    """2 つの台帳を突き合わせて、より細かい異常を洗い出す。"""
    issues: List[Issue] = []
    sorter_rows = _read_sorter_ledger(base)
    picker_rows = ledger.read_rows(base)

    if not sorter_rows and not picker_rows:
        return [
            Issue(
                code="I0",
                severity="info",
                folder_name="",
                detail="台帳が見つかりません",
                hint="--from-files なら台帳が無くても検査できます。",
            )
        ]

    # E2: 人が判断した箇所（曖昧・不明）＝疑わしい箇所
    for row in sorter_rows:
        if row.get("match_status") not in ("確定済み", "", None):
            issues.append(
                Issue(
                    code="E2",
                    severity="warning",
                    folder_name=row.get("folder_name", ""),
                    detail=(
                        f"照合が「{row.get('match_status')}」でした"
                        f"（抽出名: {row.get('extracted_name')} → "
                        f"{row.get('resolved_name')}）"
                    ),
                    hint="人が判断した箇所です。念のため確認してください。",
                )
            )
        # E4: 衝突連番で名前が変わった
        if row.get("renamed_on_collision") == "TRUE":
            issues.append(
                Issue(
                    code="E4",
                    severity="warning",
                    folder_name=row.get("folder_name", ""),
                    detail=(
                        f"同名衝突のため「{row.get('original_name')}」を"
                        f"「{row.get('final_name')}」に改名しました"
                    ),
                    hint="元の名前は台帳の original_name 列に残っています。",
                )
            )

    # E5: 元の名前が切り詰められた
    for row in picker_rows:
        if row.get("truncated") == "TRUE":
            issues.append(
                Issue(
                    code="E5",
                    severity="info",
                    folder_name=row.get("folder_name", ""),
                    detail=(
                        f"元の名前が長いため切り詰めました"
                        f"（フル名: {row.get('original_name')}）"
                    ),
                    hint="フル名は台帳の original_name 列に残っています。",
                )
            )

    # E3: マスタに無いフォルダ
    if master_names:
        known = {normalize(n) for n in master_names}
        for name in {r.get("folder_name", "") for r in sorter_rows if r.get("folder_name")}:
            if normalize(name) not in known:
                issues.append(
                    Issue(
                        code="E3",
                        severity="warning",
                        folder_name=name,
                        detail="出店者名簿に無い店舗名です",
                        hint="名簿の表記ゆれ、または未登録の可能性があります。",
                    )
                )

    # E6: 振り分けたのに顔写真の処理がされていない
    sorted_folders = {
        r.get("folder_name", "")
        for r in sorter_rows
        if r.get("result") == "moved" and r.get("folder_name")
    }
    renamed_folders = {
        r.get("folder_name", "")
        for r in picker_rows
        if r.get("event") == "rename" and r.get("result") == "ok"
    }
    for name in sorted(sorted_folders - renamed_folders):
        issues.append(
            Issue(
                code="E6",
                severity="warning",
                folder_name=name,
                detail="振り分け済みですが、顔写真がリネームされていません",
                hint="顔写真ピッカーで処理してください。",
            )
        )

    # E8: 台帳にある成果物が実在しない
    for row in picker_rows:
        if row.get("event") != "rename" or row.get("result") != "ok":
            continue
        folder = row.get("folder_name", "")
        renamed = row.get("renamed_name", "")
        if not folder or not renamed:
            continue
        if not (base / folder / renamed).exists():
            issues.append(
                Issue(
                    code="E8",
                    severity="info",
                    folder_name=folder,
                    detail=f"台帳にある「{renamed}」が見つかりません",
                    hint="取り消し・手作業での移動が行われた可能性があります。",
                )
            )

    return issues


# ------------------------------------------------------------------
# 出力
# ------------------------------------------------------------------


def write_result(base: Path, issues: List[Issue]) -> Path:
    """検証結果を CSV に書き出す（Excel でそのまま開ける）。"""
    path = base / RESULT_FILENAME
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RESULT_COLUMNS)
        writer.writeheader()
        for issue in issues:
            writer.writerow(issue._asdict())
    return path


def report(issues: List[Issue]) -> None:
    """コンソールに要約を出す。"""
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    infos = [i for i in issues if i.severity == "info"]

    for issue in errors + warnings:
        mark = "✗" if issue.severity == "error" else "!"
        where = f"[{issue.folder_name}] " if issue.folder_name else ""
        print(f"{mark} {issue.code} {where}{issue.detail}")

    print()
    print(f"異常 {len(errors)} 件 / 要確認 {len(warnings)} 件 / 参考 {len(infos)} 件")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="振り分けと顔写真の整合性を検査します。"
    )
    parser.add_argument("base", type=Path, help="対象フォルダ（事業者フォルダの親）")
    parser.add_argument(
        "--from-ledger",
        action="store_true",
        help="台帳を突き合わせる検査も行う（既定はファイルのみ）",
    )
    parser.add_argument(
        "--master", type=Path, default=None, help="出店者名簿（.xlsx/.csv）"
    )
    parser.add_argument("--sheet", default=None, help="名簿のシート名")
    parser.add_argument(
        "--column", type=int, default=None, help="店舗名の列番号（1 始まり）"
    )
    parser.add_argument(
        "--no-output", action="store_true", help="_検証結果.csv を書き出さない"
    )
    args = parser.parse_args(argv)

    base = args.base.resolve()
    if not base.is_dir():
        print(f"フォルダが見つかりません: {base}", file=sys.stderr)
        return 2

    master_names: Optional[List[str]] = None
    if args.master is not None:
        # 列を指定しなければ、見出しから店舗名らしい列を推測する
        column = (
            args.column - 1
            if args.column
            else guess_name_column(headers(args.master, args.sheet))
        )
        master_names = read_master_names(args.master, column, sheet=args.sheet)

    issues = check_from_files(base)
    if args.from_ledger:
        issues += check_from_ledger(base, master_names)

    report(issues)

    if not args.no_output:
        path = write_result(base, issues)
        print(f"検証結果: {path}")

    return 1 if any(i.severity == "error" for i in issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
