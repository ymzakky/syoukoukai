"""Tkinter GUI 本体（非同期処理・進捗表示つき）。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List, Optional

from . import excel_loader, file_ops, file_scanner, matching
from .models import MatchRow, Status
from .thumbnails import ThumbnailCache
from .widgets import DANGER_COLOR, MUTED_COLOR, RowWidget, ScrollableFrame

POLL_INTERVAL_MS = 80


class SorterApp(tk.Tk):
    """店舗名マッチング・画像振り分けアプリのメインウィンドウ。"""

    def __init__(self) -> None:
        super().__init__()
        self.title("店舗名マッチング・画像振り分けツール")
        self.geometry("1000x720")
        self.minsize(820, 560)

        # 状態
        self.excel_path: Optional[Path] = None
        self.base_dir: Optional[Path] = None
        self.master_names: List[str] = []
        self.rows: List[MatchRow] = []
        self.row_widgets: List[RowWidget] = []
        self.cache = ThumbnailCache()

        # スレッド間通信
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._cancel = threading.Event()

        self._build_ui()
        self.after(POLL_INTERVAL_MS, self._poll_queue)

    # ------------------------------------------------------------------
    # UI 構築
    # ------------------------------------------------------------------
    def _setup_styles(self) -> None:
        """名前付き ttk スタイルを用意する（テーマ自体は既定のまま）。

        色は widgets.py の配色定数と揃える。テーマによっては ``configure`` の
        ``foreground`` が効かないことがあるので ``map`` でも指定しておく。
        """
        style = ttk.Style(self)
        style.configure("Step.TLabelframe.Label", font=("", 10, "bold"))
        style.configure("Accent.TButton", font=("", 10, "bold"))
        style.configure("Danger.TButton", foreground=DANGER_COLOR)
        style.map("Danger.TButton", foreground=[("!disabled", DANGER_COLOR)])
        style.configure("Muted.TButton", foreground=MUTED_COLOR)
        style.map("Muted.TButton", foreground=[("!disabled", MUTED_COLOR)])
        style.configure("Hint.TLabel", foreground=MUTED_COLOR, font=("", 9))

    def _build_ui(self) -> None:
        """押す順に上から ①〜④ を並べ、やり直し・中断は最下部にまとめる。"""
        self._setup_styles()
        pad = {"padx": 6, "pady": 4}
        inner_pad = {"padx": 8, "pady": 4}

        # --- ① Excel マスターを開く ---
        step1 = ttk.Labelframe(
            self,
            text=" ① Excel マスターを開く ― 店舗名の一覧と、振り分け先フォルダを決めます ",
            style="Step.TLabelframe",
        )
        step1.pack(fill="x", **pad)
        row1 = ttk.Frame(step1)
        row1.pack(fill="x", **inner_pad)
        ttk.Button(
            row1, text="Excel を開く", command=self.open_excel, style="Accent.TButton"
        ).pack(side="left")
        ttk.Label(row1, text="シート:").pack(side="left", padx=(16, 2))
        self.sheet_var = tk.StringVar()
        self.sheet_combo = ttk.Combobox(
            row1, textvariable=self.sheet_var, width=16, state="readonly"
        )
        self.sheet_combo.pack(side="left")
        self.sheet_combo.bind("<<ComboboxSelected>>", lambda _e: self._reload_headers())

        ttk.Label(row1, text="照合する列:").pack(side="left", padx=(16, 2))
        self.column_var = tk.StringVar()
        self.column_combo = ttk.Combobox(
            row1, textvariable=self.column_var, width=28, state="readonly"
        )
        self.column_combo.pack(side="left")

        # --- ② 解析開始 ---
        step2 = ttk.Labelframe(
            self,
            text=" ② 解析開始 ― ファイル名から店舗名を取り出し、マスターと照合します ",
            style="Step.TLabelframe",
        )
        step2.pack(fill="x", **pad)
        row2 = ttk.Frame(step2)
        row2.pack(fill="x", **inner_pad)
        self.analyze_btn = ttk.Button(
            row2, text="解析開始", command=self.analyze, state="disabled",
            style="Accent.TButton",
        )
        self.analyze_btn.pack(side="left")
        self.progress = ttk.Progressbar(row2, mode="determinate", length=240)
        self.progress.pack(side="left", padx=(16, 8))
        self.status_lbl = ttk.Label(row2, text="Excel を開いてください。")
        self.status_lbl.pack(side="left")

        # ④ とやり直し行は先に下端へ確保しておく。後から pack すると、
        # ウィンドウが小さいときに一覧に押し出されて潰れてしまう。
        # （見た目の並びは ③ → ④ → 区切り線 → やり直し行 のまま）

        # --- やり直し・中断（イレギュラー操作） ---
        # 再分類は手入力を初期値に戻してしまうため、主要操作から切り離してここに置く。
        extra = ttk.Frame(self)
        extra.pack(side="bottom", fill="x", **pad)
        ttk.Separator(self, orient="horizontal").pack(
            side="bottom", fill="x", padx=6, pady=(6, 0)
        )

        # --- ④ 振り分け実行 ---
        step4 = ttk.Labelframe(
            self,
            text=" ④ 振り分け実行 ― 店舗名のフォルダを作って画像を移動します ",
            style="Step.TLabelframe",
        )
        step4.pack(side="bottom", fill="x", **pad)
        row4 = ttk.Frame(step4)
        row4.pack(fill="x", **inner_pad)
        self.execute_btn = ttk.Button(
            row4, text="振り分け実行（OK）", command=self.execute_move,
            state="disabled", style="Accent.TButton",
        )
        self.execute_btn.pack(side="left")

        # --- ③ 結果を確認・修正する（一覧を含むので唯一の伸縮枠） ---
        step3 = ttk.Labelframe(
            self,
            text=" ③ 結果を確認・修正する ― フォルダ名を確認し、違えば入力し直します ",
            style="Step.TLabelframe",
        )
        step3.pack(fill="both", expand=True, **pad)
        self.summary_lbl = ttk.Label(step3, text="")
        self.summary_lbl.pack(fill="x", **inner_pad)
        self.list_area = ScrollableFrame(step3)
        self.list_area.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        # やり直し行の中身（下端に確保済みの extra へ詰める）
        ttk.Label(extra, text="やり直し・中断:", style="Hint.TLabel").pack(side="left")
        ttk.Label(extra, text="確定しきい値:").pack(side="left", padx=(8, 2))
        self.confirm_var = tk.DoubleVar(value=matching.DEFAULT_CONFIRM_THRESHOLD)
        ttk.Scale(
            extra, from_=50, to=100, variable=self.confirm_var, length=120,
            command=lambda _v: self._update_thr_labels(),
        ).pack(side="left", padx=4)
        self.confirm_lbl = ttk.Label(extra, text="")
        self.confirm_lbl.pack(side="left")

        ttk.Label(extra, text="曖昧しきい値:").pack(side="left", padx=(12, 2))
        self.ambiguous_var = tk.DoubleVar(value=matching.DEFAULT_AMBIGUOUS_THRESHOLD)
        ttk.Scale(
            extra, from_=30, to=100, variable=self.ambiguous_var, length=120,
            command=lambda _v: self._update_thr_labels(),
        ).pack(side="left", padx=4)
        self.ambiguous_lbl = ttk.Label(extra, text="")
        self.ambiguous_lbl.pack(side="left")

        self.reclassify_btn = ttk.Button(
            extra, text="再分類", command=self.reclassify, state="disabled",
            style="Danger.TButton",
        )
        self.reclassify_btn.pack(side="left", padx=(12, 0))

        self.cancel_btn = ttk.Button(
            extra, text="キャンセル", command=self.cancel, state="disabled",
            style="Muted.TButton",
        )
        self.cancel_btn.pack(side="right")

        # スライダー生成後に呼ぶ必要がある。
        self._update_thr_labels()

    def _update_thr_labels(self) -> None:
        self.confirm_lbl.configure(text=f"{self.confirm_var.get():.0f}")
        self.ambiguous_lbl.configure(text=f"{self.ambiguous_var.get():.0f}")

    # ------------------------------------------------------------------
    # Excel 読み込み
    # ------------------------------------------------------------------
    def open_excel(self) -> None:
        path = filedialog.askopenfilename(
            title="店舗名マスターの Excel を選択",
            filetypes=[("Excel", "*.xlsx *.xlsm"), ("すべて", "*.*")],
        )
        if not path:
            return
        self.excel_path = Path(path)
        self.base_dir = self.excel_path.parent
        try:
            sheets = excel_loader.sheet_names(self.excel_path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("エラー", f"Excel を開けませんでした:\n{exc}")
            return
        self.sheet_combo.configure(values=sheets)
        if sheets:
            self.sheet_var.set(sheets[0])
        self._reload_headers()
        self.status_lbl.configure(
            text=f"対象フォルダ: {self.base_dir}　列を選んで「解析開始」を押してください。"
        )

    def _reload_headers(self) -> None:
        if not self.excel_path:
            return
        try:
            headers = excel_loader.read_headers(
                self.excel_path, self.sheet_var.get() or None
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("エラー", f"ヘッダーを読み込めませんでした:\n{exc}")
            return
        labels = [
            f"{i + 1}: {h}" if h else f"{i + 1}: (無題列)"
            for i, h in enumerate(headers)
        ]
        self.column_combo.configure(values=labels)
        if labels:
            self.column_var.set(labels[0])
            self.analyze_btn.configure(state="normal")

    def _selected_column_index(self) -> Optional[int]:
        value = self.column_var.get()
        if not value or ":" not in value:
            return None
        try:
            return int(value.split(":", 1)[0]) - 1
        except ValueError:
            return None

    # ------------------------------------------------------------------
    # 解析（バックグラウンド）
    # ------------------------------------------------------------------
    def analyze(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        col = self._selected_column_index()
        if col is None or not self.excel_path or not self.base_dir:
            messagebox.showwarning("確認", "照合する列を選んでください。")
            return

        self._set_busy(True)
        self._cancel.clear()
        self.summary_lbl.configure(text="")
        self.list_area.clear()
        self.row_widgets = []

        sheet = self.sheet_var.get() or None
        confirm = self.confirm_var.get()
        ambiguous = self.ambiguous_var.get()

        def work() -> None:
            try:
                master = excel_loader.read_column(self.excel_path, col, sheet)
                self._queue.put(("status", f"{len(master)} 件のマスターを読み込みました。"))
                groups = file_scanner.scan_and_group(self.base_dir)
                total_files = sum(len(v) for v in groups.values())
                self._queue.put(
                    ("status", f"{len(groups)} 店舗 / {total_files} 枚の画像を検出。サムネイル生成中…")
                )
                # サムネイルを先読み（重い処理をワーカーで）
                done = 0
                for files in groups.values():
                    for f in files:
                        if self._cancel.is_set():
                            self._queue.put(("cancelled", None))
                            return
                        self.cache.get(f)
                        done += 1
                        self._queue.put(("progress", (done, total_files)))
                rows = matching.build_rows(
                    groups, master,
                    confirm_threshold=confirm,
                    ambiguous_threshold=ambiguous,
                )
                self._queue.put(("analyze_done", (rows, master)))
            except Exception as exc:  # noqa: BLE001
                self._queue.put(("error", str(exc)))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def reclassify(self) -> None:
        """しきい値変更後に、既存グループを再分類して一覧を作り直す。"""
        if not self.rows:
            return
        # 既存 rows から groups を復元
        groups = {r.extracted_name: r.files for r in self.rows}
        rows = matching.build_rows(
            groups, self.master_names,
            confirm_threshold=self.confirm_var.get(),
            ambiguous_threshold=self.ambiguous_var.get(),
        )
        self._render_rows(rows)

    # ------------------------------------------------------------------
    # 移動実行（バックグラウンド）
    # ------------------------------------------------------------------
    def execute_move(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        for w in self.row_widgets:
            w.commit()
        targets = [r for r in self.rows if r.included and r.resolved_name]
        if not targets:
            messagebox.showinfo("確認", "振り分け対象がありません。")
            return
        total = sum(len(r.files) for r in targets)
        if not messagebox.askyesno(
            "確認",
            f"{len(targets)} フォルダ・{total} 枚の画像を移動します。よろしいですか？",
        ):
            return

        self._set_busy(True)
        self._cancel.clear()
        base_dir = self.base_dir
        rows = list(self.rows)

        def work() -> None:
            def cb(cur: int, tot: int, msg: str) -> None:
                self._queue.put(("progress", (cur, tot)))
                self._queue.put(("status", msg))

            summary = file_ops.move_files(
                rows, base_dir, progress_cb=cb, cancel_event=self._cancel
            )
            self._queue.put(("move_done", summary))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def cancel(self) -> None:
        self._cancel.set()
        self.status_lbl.configure(text="キャンセル中…")

    # ------------------------------------------------------------------
    # キュー処理（メインスレッド）
    # ------------------------------------------------------------------
    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                self._handle_message(kind, payload)
        except queue.Empty:
            pass
        self.after(POLL_INTERVAL_MS, self._poll_queue)

    def _handle_message(self, kind: str, payload: object) -> None:
        if kind == "status":
            self.status_lbl.configure(text=str(payload))
        elif kind == "progress":
            current, total = payload  # type: ignore[misc]
            self.progress.configure(maximum=max(total, 1), value=current)
        elif kind == "analyze_done":
            rows, master = payload  # type: ignore[misc]
            self.master_names = master
            self._render_rows(rows)
            self._set_busy(False)
            self.reclassify_btn.configure(state="normal")
            self.execute_btn.configure(state="normal")
            self._report_counts()
        elif kind == "move_done":
            self._set_busy(False)
            self._show_summary(payload)  # type: ignore[arg-type]
        elif kind == "cancelled":
            self._set_busy(False)
            self.status_lbl.configure(text="キャンセルしました。")
        elif kind == "error":
            self._set_busy(False)
            messagebox.showerror("エラー", str(payload))
            self.status_lbl.configure(text="エラーが発生しました。")

    def _render_rows(self, rows: List[MatchRow]) -> None:
        self.rows = rows
        self.list_area.clear()
        self.row_widgets = []
        for row in rows:
            w = RowWidget(self.list_area.inner, row, self.cache, self.master_names)
            w.pack(fill="x", expand=True, padx=2, pady=2)
            self.row_widgets.append(w)
        self._report_counts()

    def _report_counts(self) -> None:
        counts = {s: 0 for s in Status}
        for r in self.rows:
            counts[r.status] += 1
        self.summary_lbl.configure(
            text=(
                f"確定済み {counts[Status.CONFIRMED]} / "
                f"曖昧 {counts[Status.AMBIGUOUS]} / "
                f"不明 {counts[Status.UNKNOWN]}"
            )
        )

    def _show_summary(self, summary: dict) -> None:
        failed = summary.get("failed", [])
        msg = (
            f"移動完了: {summary['moved']} 枚\n"
            f"スキップ: {summary['skipped']} 枚\n"
            f"失敗: {len(failed)} 枚"
        )
        if summary.get("cancelled"):
            msg += "\n（途中キャンセルされました）"
        # どの元ファイルがどのフォルダへ行ったかは台帳にしか残らない
        # （このツールには undo が無い）ので、保存先を必ず伝える。
        logged = summary.get("logged", 0)
        if logged:
            ledger_name = Path(summary.get("ledger_path", "")).name
            msg += f"\n\n台帳に {logged} 件を記録しました。\n（{ledger_name}）"
        self.status_lbl.configure(text="振り分けが完了しました。")
        if failed:
            detail = "\n".join(f"- {p}: {e}" for p, e in failed[:20])
            messagebox.showwarning("完了（一部失敗）", msg + "\n\n" + detail)
        else:
            messagebox.showinfo("完了", msg)

    def _set_busy(self, busy: bool) -> None:
        self.analyze_btn.configure(state="disabled" if busy else "normal")
        self.execute_btn.configure(
            state="disabled" if busy or not self.rows else "normal"
        )
        # 解析中に再分類されると一覧が作り直されてしまうため、実行中は無効にする。
        self.reclassify_btn.configure(
            state="disabled" if busy or not self.rows else "normal"
        )
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if not busy:
            self.progress.configure(value=0)


def main() -> None:
    app = SorterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
