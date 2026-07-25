"""リネーム履歴（undo 用）の読み書き（GUI 非依存）。

対象フォルダ直下の ``_顔写真リネーム履歴.json`` にバッチ単位で追記する。
アプリを再起動した後でも「元に戻す」ができるよう、ディスク上に残す。

日本語がそのまま読めるよう ``ensure_ascii=False`` で保存し、
書き込みは一時ファイル → ``os.replace`` で原子的に差し替える。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional, Union

from .constants import JOURNAL_FILENAME

PathLike = Union[str, Path]


@dataclass
class JournalEntry:
    """1 ファイルのリネーム記録。

    トリミングを行った場合は ``backup`` に原本の退避先（フォルダからの相対パス）
    が入る。リネームだけを行った古い履歴には無いため、既定は空文字にしている
    （旧バージョンが書いた履歴も読めるようにするため）。
    """

    folder: str  # base からの相対パス
    original: str  # 元のファイル名
    renamed: str  # リネーム後のファイル名
    backup: str = ""  # トリミング前の原本（folder からの相対パス）。無い場合は空


@dataclass
class JournalBatch:
    """1 回の実行分の記録。"""

    batch_id: str
    created_at: str
    base_dir: str
    entries: List[JournalEntry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "created_at": self.created_at,
            "base_dir": self.base_dir,
            "entries": [asdict(e) for e in self.entries],
        }

    @staticmethod
    def from_dict(data: dict) -> "JournalBatch":
        return JournalBatch(
            batch_id=str(data.get("batch_id", "")),
            created_at=str(data.get("created_at", "")),
            base_dir=str(data.get("base_dir", "")),
            entries=[
                JournalEntry(
                    folder=str(e.get("folder", "")),
                    original=str(e.get("original", "")),
                    renamed=str(e.get("renamed", "")),
                    backup=str(e.get("backup", "")),
                )
                for e in data.get("entries", [])
            ],
        )


# ------------------------------------------------------------------


def journal_path(base: PathLike) -> Path:
    """履歴ファイルのパスを返す。"""
    return Path(base) / JOURNAL_FILENAME


def load_batches(base: PathLike) -> List[JournalBatch]:
    """履歴を読み込む。ファイルが無い・壊れている場合は空リストを返す。

    履歴が壊れていてもツール自体は動かせるべきなので、例外にはしない。
    """
    path = journal_path(base)
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001 - 不在・破損とも空扱い
        return []

    if not isinstance(data, list):
        return []
    batches: List[JournalBatch] = []
    for item in data:
        if isinstance(item, dict):
            try:
                batches.append(JournalBatch.from_dict(item))
            except Exception:  # noqa: BLE001
                continue
    return batches


def save_batches(base: PathLike, batches: List[JournalBatch]) -> None:
    """履歴を丸ごと保存する（一時ファイル経由で原子的に置換）。"""
    path = journal_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = [b.to_dict() for b in batches]
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(str(tmp), str(path))


def append_batch(base: PathLike, batch: JournalBatch) -> None:
    """バッチを 1 件追記する。"""
    batches = load_batches(base)
    batches.append(batch)
    save_batches(base, batches)


def remove_batch(base: PathLike, batch_id: str) -> None:
    """指定したバッチを履歴から削除する。"""
    batches = [b for b in load_batches(base) if b.batch_id != batch_id]
    save_batches(base, batches)


def latest_batch(base: PathLike) -> Optional[JournalBatch]:
    """最新のバッチを返す。履歴が無ければ ``None``。"""
    batches = load_batches(base)
    return batches[-1] if batches else None
