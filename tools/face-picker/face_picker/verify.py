"""振り分けの誤りを検出する（GUI 非依存）。

リネーム後のファイル名に元のファイル名が残っている（``顔写真_<元の名前>.jpg``）
ことを利用して、「この写真は本当にこの事業者のものか」を機械的に確かめる。

仕組みはごく単純で、

    フォルダ名                          … からあげ専門店コッコ
    元のファイル名から抽出した店舗名    … たこ焼き山田   ← 食い違い

を突き合わせるだけ。店舗名の抽出規則は store-sorter と同じ
「最初の ``_`` より前」で、正規化も master_check.normalize と揃えている。

**台帳が無くても動く**のがこの検査の要点。元の名前がファイル名自体に
残っているので、ファイルシステムを走査するだけで独立に再現できる。
"""

from __future__ import annotations

from pathlib import Path
from typing import List, NamedTuple, Optional, Union

from . import folder_scanner
from .master_check import normalize

PathLike = Union[str, Path]


def extract_store_name(filename: str) -> str:
    """ファイル名（stem）の先頭 ``_`` より前を店舗名として返す。

    store-sorter の file_scanner.extract_store_name と同じ規則。
    振り分け時にフォルダ名を決めた根拠と同じ計算をして、結果を照合する。
    """
    stem = Path(filename).stem
    if "_" in stem:
        return stem.split("_", 1)[0].strip()
    return stem.strip()


def check_folder_consistency(folder: PathLike) -> Optional[str]:
    """フォルダ名と、顔写真の元の名前が食い違っていれば警告文を返す。

    問題が無い場合と、判定できない場合は ``None`` を返す。判定できないのは
    次のいずれか:

    - リネーム済みの顔写真が無い（未処理）
    - 旧形式（``顔写真.jpg``）で元の名前が残っていない
    - 元の名前に ``_`` が無く、店舗名を切り出せない

    「判定できない」を警告にしないのは、旧形式で処理済みの既存データが
    大量に警告を出して、本物の食い違いが埋もれるのを避けるため。
    """
    folder_path = Path(folder)
    target = folder_scanner.existing_target(folder_path)
    if target is None:
        return None

    original_stem = folder_scanner.original_stem_from_target(target)
    if not original_stem:
        return None  # 旧形式。元の名前が分からない

    store = extract_store_name(original_stem)
    if not store:
        return None

    if normalize(store) != normalize(folder_path.name):
        return (
            f"⚠ 元の名前「{original_stem}」がフォルダ名と一致しません"
            f"（別の事業者の写真かもしれません）"
        )
    return None


class Mismatch(NamedTuple):
    """検出した食い違い 1 件。"""

    folder_name: str
    target_name: str
    original_stem: str
    extracted_name: str
    message: str


def scan_mismatches(base: PathLike) -> List[Mismatch]:
    """対象フォルダ全体を走査して、食い違いを一覧で返す。

    台帳を読まないので、台帳が消えていても・別のツールで処理していても動く。
    """
    base_path = Path(base)
    found: List[Mismatch] = []
    for folder in folder_scanner.list_business_folders(base_path):
        message = check_folder_consistency(folder)
        if message is None:
            continue
        target = folder_scanner.existing_target(folder)
        assert target is not None  # check_folder_consistency が None を返している
        original_stem = folder_scanner.original_stem_from_target(target)
        found.append(
            Mismatch(
                folder_name=folder.name,
                target_name=target.name,
                original_stem=original_stem,
                extracted_name=extract_store_name(original_stem),
                message=message,
            )
        )
    return found
