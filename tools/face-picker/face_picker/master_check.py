"""比較対象マスタ（Excel）との突き合わせ（GUI 非依存）。

Excel ブック（.xlsx/.xlsm）から事業者名の一覧を読み込み、対象フォルダ
（＝各事業者）と突き合わせて、顔写真が不足している事業者を洗い出す。
結果は 3 つに分かれる。

- **顔写真あり**: マスタに載っていて、フォルダに顔写真が用意できている。
- **不足（フォルダあり）**: フォルダはあるが顔写真が選べていない（要手動・画像なし）。
- **不足（フォルダなし）**: マスタにあるのに対応するフォルダが見つからない。

名前は NFKC 正規化 + 空白除去 + 小文字化で照合する（store-sorter の
matching.normalize と同じ規則）。store-sorter が同じマスタからフォルダを
作っているため、表記ゆらぎは軽微という前提で完全一致のみを見る
（あいまい照合＝rapidfuzz は導入しない）。

マスタは Excel で配布・更新されるため、Excel ブックをそのまま読むのが既定。
拡張子が .csv のときだけ CSV として読む（過去に書き出した CSV も引き続き
使えるようにするための後方互換）。CSV の文字コードは Excel 由来の cp932
（Shift-JIS）と UTF-8 が混在するため、BOM 付き UTF-8 → cp932 → UTF-8 の順に
試して最初に読めたものを使う。
"""

from __future__ import annotations

import csv
import io
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Union

from .models import FolderResult

PathLike = Union[str, Path]

# 文字コードの試行順。BOM 付き UTF-8 を最優先で判定できるよう utf-8-sig を先に置く。
_ENCODINGS = ("utf-8-sig", "cp932", "utf-8")

# Excel として読む拡張子。.xls（旧形式）は openpyxl では読めないため含めない。
EXCEL_SUFFIXES = (".xlsx", ".xlsm")
CSV_SUFFIXES = (".csv",)


def normalize(text: object) -> str:
    """照合用に文字列を正規化する（NFKC・空白除去・小文字化）。"""
    if text is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    normalized = normalized.replace(" ", "").replace("　", "")
    return normalized.strip().lower()


def _read_csv_rows(path: Path) -> List[List[str]]:
    """CSV を 2 次元リストとして読み込む（文字コードは自動判定）。

    どの文字コードでも読めなかった場合は、置換つき UTF-8 で読む（文字化けは
    するが、行数・列構造は保たれるため列選択の助けにはなる）。
    """
    raw = path.read_bytes()
    text: Optional[str] = None
    for encoding in _ENCODINGS:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")

    reader = csv.reader(io.StringIO(text))
    return [list(row) for row in reader]


def _read_excel_rows(path: Path, sheet: Optional[str] = None) -> List[List[str]]:
    """Excel ブックの 1 シートを 2 次元リストとして読み込む。

    ``sheet`` を省略したときはアクティブシート（＝Excel で保存したときに
    開いていたシート）を使う。数式は計算結果（``data_only``）で読む。日付や
    数値は文字列に直し、末尾の空セルだけの行は落とす。
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - 環境依存
        raise RuntimeError(
            "Excel を読むには openpyxl が必要です。"
            "`pip install openpyxl` を実行してください。"
        ) from exc

    # read_only + data_only: 大きなブックでも軽く、数式はキャッシュ値で読む。
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet is not None:
            if sheet not in workbook.sheetnames:
                raise ValueError(f"シート「{sheet}」が見つかりません")
            worksheet = workbook[sheet]
        else:
            worksheet = workbook.active

        rows: List[List[str]] = []
        for row in worksheet.iter_rows(values_only=True):
            cells = [_cell_to_text(v) for v in row]
            # 右端の空セルを削って、CSV 読み込みと同じ見た目の行にそろえる
            while cells and not cells[-1]:
                cells.pop()
            rows.append(cells)
    finally:
        workbook.close()

    # 末尾の空行を落とす（Excel は書式だけの行を持ち回ることがある）
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def _cell_to_text(value: object) -> str:
    """セルの値を照合用の文字列に直す。

    ``123.0`` のような「小数点以下が無い浮動小数」は Excel 上の見た目どおり
    ``123`` にする（事業者番号などが ``1.0`` になるのを防ぐ）。
    """
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def sheet_names(path: PathLike) -> List[str]:
    """Excel ブックのシート名一覧を返す。CSV のときは空リスト。"""
    target = Path(path)
    if target.suffix.lower() not in EXCEL_SUFFIXES:
        return []
    from openpyxl import load_workbook

    workbook = load_workbook(target, read_only=True, data_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def read_rows(path: PathLike, sheet: Optional[str] = None) -> List[List[str]]:
    """マスタを 2 次元リストとして読み込む。

    拡張子が .csv のときだけ CSV として読み、それ以外は Excel として読む
    （拡張子なしで渡された場合も Excel として扱う）。``sheet`` は Excel の
    ときだけ意味を持ち、省略時はアクティブシートを読む。
    """
    target = Path(path)
    if target.suffix.lower() in CSV_SUFFIXES:
        return _read_csv_rows(target)
    return _read_excel_rows(target, sheet)


def headers(path: PathLike, sheet: Optional[str] = None) -> List[str]:
    """1 行目（見出し行）を返す。空なら空リスト。"""
    rows = read_rows(path, sheet)
    return [c.strip() for c in rows[0]] if rows else []


def guess_name_column(header_row: Sequence[str]) -> int:
    """事業者名が入っていそうな列の番号（0 始まり）を推測する。

    見出しに「事業者」「店舗」「屋号」「団体」「名」などを含む列を優先し、
    見つからなければ先頭列（0）を返す。
    """
    keywords = ("事業者", "店舗", "屋号", "団体", "出店", "名称", "名前", "名")
    for keyword in keywords:
        for i, head in enumerate(header_row):
            if keyword in str(head):
                return i
    return 0


def read_master_names(
    path: PathLike,
    column_index: int,
    has_header: bool = True,
    sheet: Optional[str] = None,
) -> List[str]:
    """指定列（0 始まり）から事業者名の一覧を返す。

    空セルを除外し、重複を出現順を保って取り除く。``has_header`` が真なら
    先頭行を見出しとして読み飛ばす。
    """
    rows = read_rows(path, sheet)
    if has_header:
        rows = rows[1:]

    seen = set()
    names: List[str] = []
    for row in rows:
        if column_index >= len(row):
            continue
        value = row[column_index].strip()
        if not value:
            continue
        key = normalize(value)
        if not key or key in seen:
            continue
        seen.add(key)
        names.append(value)
    return names


@dataclass
class MasterComparison:
    """マスタと対象フォルダの突き合わせ結果。"""

    total: int = 0  # マスタの事業者数（重複除外後）
    with_photo: List[str] = field(default_factory=list)  # 顔写真あり
    missing_with_folder: List[str] = field(default_factory=list)  # フォルダあり・顔写真なし
    missing_no_folder: List[str] = field(default_factory=list)  # フォルダ自体が無い
    extra_folders: List[str] = field(default_factory=list)  # マスタに無いフォルダ

    @property
    def missing(self) -> List[str]:
        """顔写真が不足している事業者（フォルダ有無を問わず）。"""
        return self.missing_with_folder + self.missing_no_folder

    @property
    def missing_count(self) -> int:
        return len(self.missing_with_folder) + len(self.missing_no_folder)


def compare(
    master_names: Sequence[str], results: Sequence[FolderResult]
) -> MasterComparison:
    """マスタと解析結果を突き合わせ、各 ``FolderResult`` に印を付けて集計を返す。

    副作用として、``results`` の各要素に ``in_master`` / ``master_missing`` を
    設定する（画面のハイライトはこのフラグを見る）。同じ関数を選択変更のたびに
    呼び直せるよう、マスタに無いフォルダのフラグも毎回リセットする。
    """
    # 正規化名 → 最初に一致したフォルダ（重複フォルダ名はまず起きない前提）
    norm_to_result: dict = {}
    for result in results:
        norm_to_result.setdefault(normalize(result.display_name), result)

    comparison = MasterComparison(total=len(master_names))
    master_norms = set()

    for name in master_names:
        key = normalize(name)
        master_norms.add(key)
        result = norm_to_result.get(key)
        if result is None:
            comparison.missing_no_folder.append(name)
            continue
        result.in_master = True
        if result.has_face_photo:
            result.master_missing = False
            comparison.with_photo.append(name)
        else:
            result.master_missing = True
            comparison.missing_with_folder.append(name)

    # マスタに載っていないフォルダ（＝比較対象外）。フラグは毎回リセットする。
    for result in results:
        if normalize(result.display_name) not in master_norms:
            result.in_master = False
            result.master_missing = False
            comparison.extra_folders.append(result.display_name)

    return comparison


def clear(results: Sequence[FolderResult]) -> None:
    """マスタ照合の印を消す（マスタを外したときに使う）。"""
    for result in results:
        result.in_master = None
        result.master_missing = False
