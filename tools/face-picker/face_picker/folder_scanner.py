"""事業者フォルダと画像の走査（GUI 非依存）。

store-sorter が作った ``<base>/事業者名/画像...`` という 1 階層の構成を前提とする。
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Union

from .constants import COLLECT_DIRNAME, IMAGE_EXTENSIONS, TARGET_STEM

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


def existing_target(folder: PathLike) -> Optional[Path]:
    """フォルダ内に既に ``顔写真.*`` があればそのパスを返す。

    冪等な再実行（処理済みフォルダのスキップ）の判定に使う。
    """
    for path in list_images(folder):
        if path.stem == TARGET_STEM:
            return path
    return None
