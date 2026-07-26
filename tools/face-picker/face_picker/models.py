"""データモデル（GUI 非依存）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class FaceBox:
    """検出された顔の矩形（検出時の縮小画像上の座標）。"""

    x: int
    y: int
    w: int
    h: int

    @property
    def area(self) -> int:
        return self.w * self.h

    @property
    def center(self) -> Tuple[float, float]:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)


@dataclass
class Candidate:
    """1 画像あたり 1 件の顔写真候補。

    1 枚の画像に複数の顔が写っている場合は、最もスコアの高い顔だけを採用する。
    顔が検出されなかった画像も ``face=None`` の候補として保持し、手動選択の
    対象にできるようにする（自動検出が外れた場合の受け皿）。
    """

    path: Path
    face: Optional[FaceBox] = None
    score: float = 0.0
    area_score: float = 0.0
    center_score: float = 0.0
    plainness: float = 0.0
    bg_std: float = 0.0
    eyes_found: int = 0
    is_frontal: bool = True
    error: Optional[str] = None
    # 検出に使った画像の (高さ, 幅)。サムネイル上へ顔枠を描く際の座標変換に使う。
    source_shape: Optional[Tuple[int, int]] = None

    @property
    def has_face(self) -> bool:
        return self.face is not None


class FolderStatus(Enum):
    """フォルダ単位の判定結果。"""

    AUTO = "自動確定"
    UNRESOLVED = "要手動"
    DONE = "処理済み"
    EMPTY = "画像なし"


@dataclass
class FolderResult:
    """1 事業者フォルダの解析結果。"""

    folder: Path
    images: List[Path] = field(default_factory=list)
    candidates: List[Candidate] = field(default_factory=list)
    status: FolderStatus = FolderStatus.UNRESOLVED
    chosen: Optional[Path] = None
    auto_chosen: Optional[Path] = None
    overridden: bool = False
    close_call: bool = False
    note: str = ""
    # 比較マスタ（CSV）との突き合わせ結果。マスタ未読込のあいだは ``None``。
    #   in_master     … マスタにこの事業者名が載っているか
    #   master_missing … マスタに載っているのに顔写真が無い（＝画面で強調する対象）
    in_master: Optional[bool] = None
    master_missing: bool = False

    @property
    def display_name(self) -> str:
        return self.folder.name

    @property
    def is_actionable(self) -> bool:
        """リネーム対象になりうるか（選択済みで、未処理のフォルダ）。"""
        return self.chosen is not None and self.status in (
            FolderStatus.AUTO,
            FolderStatus.UNRESOLVED,
        )

    @property
    def has_face_photo(self) -> bool:
        """この事業者の顔写真が用意できているか。

        マスタ照合で「顔写真あり／不足」を分けるための判定。
        自動確定・手動選択済み（AUTO かつ ``chosen`` あり）と、既に
        ``顔写真.*`` がある処理済み（DONE）を「あり」とみなす。
        未解決（UNRESOLVED）や画像なし（EMPTY）は「不足」。
        """
        return self.chosen is not None and self.status in (
            FolderStatus.AUTO,
            FolderStatus.DONE,
        )

    def choose(self, path: Optional[Path]) -> None:
        """ユーザーの手動選択を反映する。

        自動判定と異なる写真が選ばれた場合は ``overridden`` を立て、
        GUI で「変更済み」バッジを表示できるようにする。
        """
        self.chosen = path
        self.overridden = path != self.auto_chosen
        if path is not None and self.status is FolderStatus.UNRESOLVED:
            # 手動で選ばれた時点で、その行は確定済みとして扱う
            self.status = FolderStatus.AUTO
