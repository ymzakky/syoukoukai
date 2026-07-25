"""Tkinter GUI 本体（非同期処理・進捗表示つき）。

store-sorter の app.py と同じ非同期の型を踏襲する:
``threading.Thread(daemon=True)`` + ``queue.Queue`` + ``after()`` のドレインループ。
Tk の API を触るのはメインスレッドの ``_handle_message`` の中だけ。
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List, Optional

from . import cascade_loader, journal, pipeline, rename_ops
from .constants import DEFAULT_ACCEPT_THRESHOLD
from .models import FolderResult, FolderStatus
from .thumbnails import ThumbnailCache
from .widgets import FolderRow, ScrollableFrame

POLL_INTERVAL_MS = 80

FILTER_ALL = "すべて"
FILTER_UNRESOLVED = "要手動のみ"
FILTER_CLOSE = "僅差のみ"
FILTER_AUTO = "自動確定のみ"


def app_dir() -> Path:
    """実行プログラム（exe またはスクリプト）が置かれているフォルダを返す。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(sys.argv[0]).resolve().parent


class FacePickerApp(tk.Tk):
    """顔写真ピッカーのメインウィンドウ。"""

    def __init__(self) -> None:
        super().__init__()
        self.title("顔写真ピッカー（身分証明書用 顔写真 抽出ツール）")
        self.geometry("1100x760")
        self.minsize(900, 600)

        # 状態
        self.base_dir: Optional[Path] = None
        self.results: List[FolderResult] = []
        self.row_widgets: List[FolderRow] = []
        self.cache = ThumbnailCache()

        # スレッド間通信
        self._queue: "queue.Queue[tuple]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._cancel = threading.Event()

        self._build_ui()
        self.after(POLL_INTERVAL_MS, self._poll_queue)
        self._check_environment()

    # ------------------------------------------------------------------
    # UI 構築
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 4}

        # --- ツールバー ---
        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", **pad)
        ttk.Button(
            toolbar, text="対象フォルダを選ぶ", command=self.choose_folder
        ).pack(side="left")
        self.folder_lbl = ttk.Label(toolbar, text="（未選択）")
        self.folder_lbl.pack(side="left", padx=8)

        self.rescan_done_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toolbar,
            text="処理済みフォルダも再解析する",
            variable=self.rescan_done_var,
        ).pack(side="left", padx=(12, 0))

        self.crop_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            toolbar,
            text="顔を中央にトリミング（縦4cm×横3cm）",
            variable=self.crop_var,
        ).pack(side="left", padx=(12, 0))

        self.analyze_btn = ttk.Button(
            toolbar, text="自動検出を開始", command=self.analyze, state="disabled"
        )
        self.analyze_btn.pack(side="left", padx=(12, 0))

        # --- しきい値 ---
        thr = ttk.Frame(self)
        thr.pack(fill="x", **pad)
        ttk.Label(thr, text="採用しきい値:").pack(side="left")
        self.threshold_var = tk.DoubleVar(value=DEFAULT_ACCEPT_THRESHOLD)
        ttk.Scale(
            thr,
            from_=0.20,
            to=0.80,
            variable=self.threshold_var,
            length=200,
            command=lambda _v: self._update_threshold_label(),
        ).pack(side="left", padx=4)
        self.threshold_lbl = ttk.Label(thr, text="")
        self.threshold_lbl.pack(side="left")
        self.rejudge_btn = ttk.Button(
            thr, text="再判定", command=self.rejudge, state="disabled"
        )
        self.rejudge_btn.pack(side="left", padx=(12, 0))
        self._update_threshold_label()

        ttk.Label(thr, text="　表示:").pack(side="left", padx=(16, 2))
        self.filter_var = tk.StringVar(value=FILTER_ALL)
        filter_combo = ttk.Combobox(
            thr,
            textvariable=self.filter_var,
            values=[FILTER_ALL, FILTER_UNRESOLVED, FILTER_CLOSE, FILTER_AUTO],
            width=12,
            state="readonly",
        )
        filter_combo.pack(side="left")
        filter_combo.bind("<<ComboboxSelected>>", lambda _e: self._render_rows())

        # --- 進捗 ---
        prog = ttk.Frame(self)
        prog.pack(fill="x", **pad)
        self.progress = ttk.Progressbar(prog, mode="determinate", length=300)
        self.progress.pack(side="left")
        self.status_lbl = ttk.Label(prog, text="対象フォルダを選んでください。")
        self.status_lbl.pack(side="left", padx=8)

        # --- 一覧 ---
        self.list_area = ScrollableFrame(self)
        self.list_area.pack(fill="both", expand=True, padx=6, pady=4)

        # --- アクション ---
        action = ttk.Frame(self)
        action.pack(fill="x", **pad)
        self.commit_btn = ttk.Button(
            action, text="リネームを実行", command=self.commit, state="disabled"
        )
        self.commit_btn.pack(side="left")
        self.cancel_btn = ttk.Button(
            action, text="キャンセル", command=self.cancel, state="disabled"
        )
        self.cancel_btn.pack(side="left", padx=6)
        self.undo_btn = ttk.Button(
            action, text="元に戻す", command=self.undo, state="disabled"
        )
        self.undo_btn.pack(side="left", padx=(18, 0))
        self.summary_lbl = ttk.Label(action, text="")
        self.summary_lbl.pack(side="left", padx=8)

    def _update_threshold_label(self) -> None:
        self.threshold_lbl.configure(text=f"{self.threshold_var.get():.2f}")

    def _check_environment(self) -> None:
        """起動時に顔検出の準備が整っているか確認する。"""
        message = cascade_loader.preflight_check()
        if message:
            self.status_lbl.configure(
                text="顔検出を利用できません。詳細はエラー表示を確認してください。",
                foreground="#c5221f",
            )
            messagebox.showerror("顔検出を初期化できません", message)

    # ------------------------------------------------------------------
    # フォルダ選択
    # ------------------------------------------------------------------
    def choose_folder(self) -> None:
        path = filedialog.askdirectory(
            title="事業者フォルダが入っているフォルダを選択",
            initialdir=str(app_dir()),
        )
        if not path:
            return
        self.base_dir = Path(path)
        self.folder_lbl.configure(text=str(self.base_dir))
        self.analyze_btn.configure(state="normal")
        self.results = []
        self.list_area.clear()
        self.row_widgets = []
        self.commit_btn.configure(state="disabled")
        self.rejudge_btn.configure(state="disabled")
        self.summary_lbl.configure(text="")
        self._refresh_undo_button()
        self.status_lbl.configure(
            text="「自動検出を開始」を押してください。", foreground="black"
        )

    def _refresh_undo_button(self) -> None:
        """履歴の有無に応じて「元に戻す」ボタンを切り替える。"""
        if not self.base_dir:
            self.undo_btn.configure(state="disabled")
            return
        batch = journal.latest_batch(self.base_dir)
        if batch is None:
            self.undo_btn.configure(state="disabled")
            return
        self.undo_btn.configure(state="normal")
        self.status_lbl.configure(
            text=(
                f"直前の実行（{batch.batch_id}・{len(batch.entries)} 件）を"
                "「元に戻す」で取り消せます。"
            )
        )

    # ------------------------------------------------------------------
    # 解析
    # ------------------------------------------------------------------
    def analyze(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        if not self.base_dir:
            messagebox.showwarning("確認", "対象フォルダを選んでください。")
            return

        self._set_busy(True)
        self._cancel.clear()
        self.list_area.clear()
        self.row_widgets = []
        self.summary_lbl.configure(text="")

        base_dir = self.base_dir
        threshold = self.threshold_var.get()
        skip_done = not self.rescan_done_var.get()

        def work() -> None:
            try:
                self._queue.put(("status", "フォルダを解析しています…"))

                def cb(current: int, total: int, message: str) -> None:
                    self._queue.put(("progress", (current, total)))
                    self._queue.put(("status", message))

                results = pipeline.analyze_all(
                    base_dir,
                    accept_threshold=threshold,
                    skip_done=skip_done,
                    progress_cb=cb,
                    cancel_event=self._cancel,
                )
                # サムネイルを先読みしておくと一覧描画が速い
                total_images = sum(len(r.images) for r in results)
                done = 0
                for result in results:
                    for path in result.images:
                        if self._cancel.is_set():
                            break
                        self.cache.get(path)
                        done += 1
                        if done % 5 == 0:
                            self._queue.put(("progress", (done, total_images)))
                self._queue.put(("analyze_done", results))
            except Exception as exc:  # noqa: BLE001
                self._queue.put(("error", str(exc)))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def rejudge(self) -> None:
        """しきい値だけ変えて再判定する（再検出はしない）。"""
        if not self.results:
            return
        self.results = pipeline.rescore_all(
            self.results, accept_threshold=self.threshold_var.get()
        )
        self._render_rows()
        self._report_counts()

    # ------------------------------------------------------------------
    # リネーム実行
    # ------------------------------------------------------------------
    def commit(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        if not self.base_dir:
            return

        plans = rename_ops.plan_renames(self.results)
        if not plans:
            messagebox.showinfo("確認", "リネーム対象がありません。")
            return

        crop = bool(self.crop_var.get())
        detail = (
            "「顔写真」にリネームし、顔が中央に来るよう\n"
            "縦 4cm × 横 3cm（3:4）にトリミングします。"
            if crop
            else "「顔写真」にリネームします。"
        )
        if not messagebox.askyesno(
            "確認",
            f"{len(plans)} 件の写真を\n{detail}\n\n"
            "よろしいですか？\n\n"
            "（実行後は「元に戻す」で取り消せます。\n"
            "　トリミング前の写真も元に戻ります）",
        ):
            return

        self._set_busy(True)
        self._cancel.clear()
        base_dir = self.base_dir
        results = list(self.results)

        def work() -> None:
            try:

                def cb(current: int, total: int, message: str) -> None:
                    self._queue.put(("progress", (current, total)))
                    self._queue.put(("status", message))

                summary = rename_ops.commit_renames(
                    results,
                    base_dir,
                    progress_cb=cb,
                    cancel_event=self._cancel,
                    crop=crop,
                )
                self._queue.put(("commit_done", summary))
            except Exception as exc:  # noqa: BLE001
                self._queue.put(("error", str(exc)))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def undo(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        if not self.base_dir:
            return
        batch = journal.latest_batch(self.base_dir)
        if batch is None:
            messagebox.showinfo("確認", "元に戻せる履歴がありません。")
            return
        if not messagebox.askyesno(
            "確認",
            f"直前の実行（{len(batch.entries)} 件）のリネームを元に戻します。\n"
            "よろしいですか？",
        ):
            return

        self._set_busy(True)
        base_dir = self.base_dir

        def work() -> None:
            try:

                def cb(current: int, total: int, message: str) -> None:
                    self._queue.put(("progress", (current, total)))
                    self._queue.put(("status", message))

                # 取り消しは中断すると中途半端になるためキャンセル不可
                result = rename_ops.undo_batch(base_dir, progress_cb=cb)
                self._queue.put(("undo_done", result))
            except Exception as exc:  # noqa: BLE001
                self._queue.put(("error", str(exc)))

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
            self.status_lbl.configure(text=str(payload), foreground="black")
        elif kind == "progress":
            current, total = payload  # type: ignore[misc]
            self.progress.configure(maximum=max(total, 1), value=current)
        elif kind == "analyze_done":
            self.results = payload  # type: ignore[assignment]
            self._render_rows()
            self._set_busy(False)
            self.rejudge_btn.configure(state="normal")
            self.commit_btn.configure(state="normal")
            self._report_counts()
            self.status_lbl.configure(text="解析が完了しました。内容を確認してください。")
        elif kind == "commit_done":
            self._set_busy(False)
            self._show_commit_summary(payload)  # type: ignore[arg-type]
        elif kind == "undo_done":
            self._set_busy(False)
            self._show_undo_summary(payload)  # type: ignore[arg-type]
        elif kind == "cancelled":
            self._set_busy(False)
            self.status_lbl.configure(text="キャンセルしました。")
        elif kind == "error":
            self._set_busy(False)
            messagebox.showerror("エラー", str(payload))
            self.status_lbl.configure(text="エラーが発生しました。")

    # ------------------------------------------------------------------
    # 描画
    # ------------------------------------------------------------------
    def _visible_results(self) -> List[FolderResult]:
        mode = self.filter_var.get()
        if mode == FILTER_UNRESOLVED:
            return [r for r in self.results if r.status is FolderStatus.UNRESOLVED]
        if mode == FILTER_CLOSE:
            return [r for r in self.results if r.close_call or r.overridden]
        if mode == FILTER_AUTO:
            return [r for r in self.results if r.status is FolderStatus.AUTO]
        return list(self.results)

    def _render_rows(self) -> None:
        self.list_area.clear()
        self.row_widgets = []
        visible = self._visible_results()
        if not visible:
            ttk.Label(
                self.list_area.inner, text="表示する項目がありません。"
            ).pack(padx=12, pady=12)
            return
        for result in visible:
            row = FolderRow(
                self.list_area.inner, result, self.cache, on_change=self._on_row_changed
            )
            row.pack(fill="x", expand=True, padx=2, pady=2)
            self.row_widgets.append(row)

    def _on_row_changed(self, _result: FolderResult) -> None:
        self._report_counts()

    def _report_counts(self) -> None:
        counts = pipeline.count_by_status(self.results)
        close = sum(1 for r in self.results if r.close_call)
        changed = sum(1 for r in self.results if r.overridden)
        self.summary_lbl.configure(
            text=(
                f"自動確定 {counts[FolderStatus.AUTO]} / "
                f"要手動 {counts[FolderStatus.UNRESOLVED]} / "
                f"処理済み {counts[FolderStatus.DONE]} / "
                f"画像なし {counts[FolderStatus.EMPTY]}"
                f"　（僅差 {close}・変更済み {changed}）"
            )
        )

    def _show_commit_summary(self, summary: dict) -> None:
        failed = summary.get("failed", [])
        message = f"リネーム完了: {summary['renamed']} 件\n"
        if summary.get("cropped"):
            message += f"トリミング完了: {summary['cropped']} 件（縦4cm×横3cm）\n"
        message += (
            f"スキップ: {summary['skipped']} 件\n"
            f"失敗: {len(failed)} 件"
        )
        if summary.get("cancelled"):
            message += "\n（途中でキャンセルされました。実行済みの分は元に戻せます）"
        self.status_lbl.configure(text="リネームが完了しました。")
        self._refresh_undo_button()
        if failed:
            detail = "\n".join(f"- {p}: {e}" for p, e in failed[:20])
            messagebox.showwarning("完了（一部失敗）", message + "\n\n" + detail)
        else:
            messagebox.showinfo("完了", message)
        # 実行後の状態を反映するため再解析を促す
        self.commit_btn.configure(state="disabled")

    def _show_undo_summary(self, result: dict) -> None:
        if result.get("message"):
            messagebox.showinfo("確認", str(result["message"]))
            self._refresh_undo_button()
            return
        failed = result.get("failed", [])
        message = (
            f"元に戻した件数: {result['restored']} 件\n"
            f"スキップ: {result['skipped']} 件\n"
            f"失敗: {len(failed)} 件"
        )
        self.status_lbl.configure(text="取り消しが完了しました。再度解析してください。")
        self._refresh_undo_button()
        if failed:
            detail = "\n".join(f"- {p}: {e}" for p, e in failed[:20])
            messagebox.showwarning("完了（一部失敗）", message + "\n\n" + detail)
        else:
            messagebox.showinfo("完了", message)

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.analyze_btn.configure(
            state="disabled" if busy or not self.base_dir else "normal"
        )
        self.commit_btn.configure(
            state="disabled" if busy or not self.results else "normal"
        )
        self.rejudge_btn.configure(
            state="disabled" if busy or not self.results else "normal"
        )
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if busy:
            self.undo_btn.configure(state="disabled")
        else:
            self._refresh_undo_button()
            self.progress.configure(value=0)


def main() -> None:
    app = FacePickerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
