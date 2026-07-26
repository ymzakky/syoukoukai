"""再利用 GUI ウィジェット（Tkinter）。

``ScrollableFrame`` と ``show_preview`` は store-sorter の widgets.py から流用。
``ThumbTile`` / ``FolderRow`` が本ツール固有のタイル表示。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable, Dict, List, Optional

from PIL import ImageTk

from .models import Candidate, FolderResult, FolderStatus
from .thumbnails import ThumbnailCache, draw_face_box, load_preview

# ステータス別の色
STATUS_COLORS: Dict[FolderStatus, str] = {
    FolderStatus.AUTO: "#e6f4ea",  # 緑系
    FolderStatus.UNRESOLVED: "#fff4d6",  # 黄系
    FolderStatus.DONE: "#eeeeee",  # 灰系
    FolderStatus.EMPTY: "#fde7e7",  # 赤系
}
STATUS_ACCENT: Dict[FolderStatus, str] = {
    FolderStatus.AUTO: "#137333",
    FolderStatus.UNRESOLVED: "#b06000",
    FolderStatus.DONE: "#5f6368",
    FolderStatus.EMPTY: "#c5221f",
}

TILE_WIDTH = 156  # タイル 1 枚の占有幅（余白込み）
SELECTED_COLOR = "#137333"
UNSELECTED_COLOR = "#cccccc"

# マスタ照合で顔写真が不足している行を強調する色（赤系）。
MASTER_MISSING_COLOR = "#c5221f"

# 「やり直し・中断」など、主要操作より控えめに見せたい部品の色。
DANGER_COLOR = "#c5221f"  # 元に戻す（取り消し）
MUTED_COLOR = "#5f6368"  # 再判定・キャンセル・補足ラベル


class ScrollableFrame(ttk.Frame):
    """縦スクロール可能な内部フレームを持つコンテナ。"""

    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self.canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.inner = ttk.Frame(self.canvas)

        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner_configure(self, _event: object) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self, _event: object) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _unbind_wheel(self, _event: object) -> None:
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _on_mousewheel(self, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(delta, "units")

    def clear(self) -> None:
        for child in list(self.inner.winfo_children()):
            child.destroy()


def show_preview(parent: tk.Misc, path: Path) -> None:
    """画像を別ウィンドウで拡大表示する。"""
    image = load_preview(path)
    win = tk.Toplevel(parent)
    win.title(Path(path).name)
    if image is None:
        ttk.Label(win, text="画像を読み込めませんでした:\n" + str(path)).pack(
            padx=20, pady=20
        )
        return
    photo = ImageTk.PhotoImage(image)
    label = ttk.Label(win, image=photo)
    label.image = photo  # GC 防止
    label.pack(padx=8, pady=8)
    ttk.Label(win, text=Path(path).name).pack(pady=(0, 8))
    win.bind("<Escape>", lambda _e: win.destroy())


# ------------------------------------------------------------------


class ThumbTile(tk.Frame):
    """1 画像のサムネイルタイル。

    クリックで選択（＝この写真を顔写真にする）、ダブルクリックで拡大表示。
    選択中は太い緑枠、非選択は細いグレー枠で表す。
    """

    def __init__(
        self,
        parent: tk.Misc,
        candidate: Candidate,
        cache: ThumbnailCache,
        on_select: Callable[[Path], None],
        on_preview: Callable[[Path], None],
        selected: bool = False,
        bg: str = "#ffffff",
    ) -> None:
        super().__init__(parent, bg=bg)
        self.candidate = candidate
        self.path = candidate.path
        self._on_select = on_select
        self._on_preview = on_preview

        border = SELECTED_COLOR if selected else UNSELECTED_COLOR
        self._holder = tk.Frame(
            self,
            bg=border,
            highlightbackground=border,
            highlightthickness=3 if selected else 1,
        )
        self._holder.pack(padx=3, pady=3)

        image = cache.get(self.path)
        if image is None:
            self._label = tk.Label(
                self._holder, text="読込\n不可", width=16, height=7, bg="#dddddd"
            )
        else:
            if candidate.face is not None and candidate.source_shape:
                image = draw_face_box(image, candidate.face, candidate.source_shape)
            photo = ImageTk.PhotoImage(image)
            self._photo = photo  # GC 防止
            self._label = tk.Label(self._holder, image=photo, bg=bg, cursor="hand2")
        self._label.pack()

        caption = self.path.name
        if len(caption) > 18:
            caption = caption[:17] + "…"
        score_text = f"  {candidate.score:.2f}" if candidate.has_face else ""
        self._caption = tk.Label(
            self, text=caption + score_text, bg=bg, font=("", 8), cursor="hand2"
        )
        self._caption.pack()

        for widget in (self._label, self._caption, self._holder):
            widget.bind("<Button-1>", self._clicked)
            widget.bind("<Double-Button-1>", self._double_clicked)

    def _clicked(self, _event: object) -> None:
        self._on_select(self.path)

    def _double_clicked(self, _event: object) -> None:
        self._on_preview(self.path)

    def set_selected(self, selected: bool) -> None:
        """枠線だけを更新する（サムネイルは作り直さない）。"""
        border = SELECTED_COLOR if selected else UNSELECTED_COLOR
        self._holder.configure(
            bg=border, highlightbackground=border, highlightthickness=3 if selected else 1
        )


class FolderRow(ttk.Frame):
    """1 事業者フォルダの行。フォルダ内の全画像をタイルで並べる。

    自動確定行は選ばれた写真が緑枠になり、未解決行はすべて非選択で表示される。
    どちらもクリックで選び直せる（決定 3 の誤採用に対するレビュー手段）。
    """

    def __init__(
        self,
        parent: tk.Misc,
        result: FolderResult,
        cache: ThumbnailCache,
        on_change: Callable[[FolderResult], None],
    ) -> None:
        super().__init__(parent, relief="ridge", borderwidth=1)
        self.result = result
        self.cache = cache
        self._on_change = on_change
        self._tiles: List[ThumbTile] = []
        self._columns = 0

        color = STATUS_COLORS.get(result.status, "#ffffff")
        self._color = color

        container = tk.Frame(self, bg=color)
        container.pack(fill="both", expand=True)

        self._header = tk.Frame(container, bg=color)
        self._header.pack(fill="x", padx=8, pady=(6, 2))
        self._status_label = tk.Label(
            self._header, text="", bg=color, font=("", 10, "bold")
        )
        self._status_label.pack(side="left")
        self._name_label = tk.Label(
            self._header, text=f"　{result.display_name}", bg=color, font=("", 10)
        )
        self._name_label.pack(side="left")
        # マスタ照合で「顔写真なし」と判定された行に付ける強調バッジ。
        # 通常は空文字で場所だけ確保しておき、refresh_header で出し入れする。
        self._master_label = tk.Label(
            self._header, text="", bg=color, font=("", 9, "bold"), fg=MASTER_MISSING_COLOR
        )
        self._master_label.pack(side="left", padx=(8, 0))
        self._note_label = tk.Label(self._header, text="", bg=color, font=("", 9))
        self._note_label.pack(side="left", padx=(8, 0))

        self._grid = tk.Frame(container, bg=color)
        self._grid.pack(fill="x", padx=8, pady=(0, 6))

        self._build_tiles()
        self.refresh_header()
        self._grid.bind("<Configure>", self._reflow)

    # ------------------------------------------------------------------
    def _build_tiles(self) -> None:
        candidates = self.result.candidates
        if not candidates:
            # 処理済み・画像なしなど、候補を持たない行
            for path in self.result.images:
                candidates = candidates + [Candidate(path=path)]

        for candidate in candidates:
            tile = ThumbTile(
                self._grid,
                candidate,
                self.cache,
                on_select=self._select,
                on_preview=lambda p: show_preview(self, p),
                selected=(self.result.chosen == candidate.path),
                bg=self._color,
            )
            self._tiles.append(tile)

    def _reflow(self, event: tk.Event) -> None:
        """親の幅から列数を計算し、変わった時だけタイルを並べ直す。

        列数が同じなら何もしないことで、``<Configure>`` の連鎖による
        チラつきと無限ループを防ぐ。
        """
        if not self._tiles:
            return
        columns = max(1, int(event.width) // TILE_WIDTH)
        if columns == self._columns:
            return
        self._columns = columns
        for index, tile in enumerate(self._tiles):
            tile.grid_configure(
                row=index // columns, column=index % columns, padx=2, pady=2
            )

    def _select(self, path: Path) -> None:
        self.result.choose(path)
        for tile in self._tiles:
            tile.set_selected(tile.path == path)
        self.refresh_header()
        self._on_change(self.result)

    # ------------------------------------------------------------------
    def refresh_header(self) -> None:
        """ステータス表示・備考を現在の状態に合わせて更新する。"""
        result = self.result
        accent = STATUS_ACCENT.get(result.status, "#333333")
        label = result.status.value
        if result.overridden:
            label += "（変更済み）"
        elif result.close_call:
            label += "（僅差・要確認）"
        self._status_label.configure(text=f"● {label}", fg=accent)

        # マスタ照合済みの行だけ、顔写真の充足状況をバッジで示す。
        if result.master_missing:
            self._master_label.configure(text="⚠ 顔写真なし（マスタ）")
        elif result.in_master:
            self._master_label.configure(text="✓ マスタ照合済", fg="#137333")
        else:
            self._master_label.configure(text="", fg=MASTER_MISSING_COLOR)

        chosen = result.chosen.name if result.chosen else "未選択"
        count = len(result.images)
        self._note_label.configure(
            text=f"{count} 枚　選択中: {chosen}　{result.note}", fg="#444444"
        )
