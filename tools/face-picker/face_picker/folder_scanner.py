"""事業者フォルダと画像の走査（GUI 非依存）。

store-sorter が作った ``<base>/事業者名/画像...`` という 1 階層の構成を前提とする。
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Union

from .constants import (
    COLLECT_DIRNAME,
    IMAGE_EXTENSIONS,
    TARGET_SEPARATOR,
    TARGET_STEM,
)

PathLike = Union[str, Path]


def is_image(path: Path) -> bool:
    """画像拡張子かどうか。"""
    return path.suffix.lower() in IMAGE_EXTENSIONS


def list_business_folders(base: PathLike) -> List[Path]:
    """``base`` 直下のサブフォルダを名前順で返す。

    ``.`` や ``_`` で始まるフォルダは、隠しフォルダや作業用フォルダと見なして除外する
    （履歴 JSON を置く場所と衝突させないため）。まとめ先の ``差込用顔写真`` は
    ``_`` 始まりではないので名前で明示的に除外する（再解析時に事業者フォルダとして
    拾わせないため）。
    """
    base_path = Path(base)
    if not base_path.is_dir():
        return []
    folders = [
        p
        for p in base_path.iterdir()
        if p.is_dir()
        and not p.name.startswith((".", "_"))
        and p.name != COLLECT_DIRNAME
    ]
    return sorted(folders, key=lambda p: p.name)


def list_images(folder: PathLike) -> List[Path]:
    """フォルダ直下の画像ファイルを名前順で返す。"""
    folder_path = Path(folder)
    if not folder_path.is_dir():
        return []
    return sorted(
        (p for p in folder_path.iterdir() if p.is_file() and is_image(p)),
        key=lambda p: p.name,
    )


# リネーム済みファイル名の接頭辞（``顔写真_``）
_TARGET_PREFIX = f"{TARGET_STEM}{TARGET_SEPARATOR}"


def is_target_name(path: PathLike) -> bool:
    """リネーム済みの顔写真のファイル名かどうか。

    2 つの形式を受け付ける:

    - ``顔写真.jpg`` … 旧形式。元の名前を残さない版で処理したフォルダ。
      **既存の実データがあるので、必ず処理済みとして扱えること。**
    - ``顔写真_<元のファイル名の stem>.jpg`` … 現行形式。

    前方一致にしているので ``顔写真候補.jpg`` のような別ファイルは対象外になる
    （区切りを ``_`` にした理由でもある）。
    """
    stem = Path(path).stem
    return stem == TARGET_STEM or stem.startswith(_TARGET_PREFIX)


def original_stem_from_target(path: PathLike) -> str:
    """リネーム済みファイル名に埋め込まれた「元の名前」を取り出す。

    旧形式（``顔写真.jpg``）には元の名前が入っていないので空文字を返す。
    整合性チェック（verify.py）が「元の名前が分かるかどうか」の判定に使う。
    """
    stem = Path(path).stem
    if stem.startswith(_TARGET_PREFIX):
        return stem[len(_TARGET_PREFIX) :]
    return ""


def existing_target(folder: PathLike) -> Optional[Path]:
    """フォルダ内に既にリネーム済みの顔写真があればそのパスを返す。

    冪等な再実行（処理済みフォルダのスキップ）の判定と、差込用まとめの
    入力探索に使う。

    新旧が混在する場合は**現行形式を優先**する。旧形式で処理したフォルダを
    現行版で再処理すると 2 つ並びうるため、元の名前を持っている方を選ぶ。
    """
    fallback: Optional[Path] = None
    for path in list_images(folder):
        if path.stem == TARGET_STEM:
            # 旧形式。現行形式が見つからなかった場合に使う。
            if fallback is None:
                fallback = path
        elif path.stem.startswith(_TARGET_PREFIX):
            return path
    return fallback
