"""リネーム済みの顔写真を 1 つのフォルダへまとめる（GUI 非依存）。

各事業者フォルダ直下の ``顔写真.*`` を、対象フォルダ（base）直下の
``差込用顔写真`` フォルダへ ``<事業者名>.jpg`` としてコピーする。
差し込み印刷（Word の差し込み印刷等）で使うことを想定し、出力は必ず
``.jpg`` に統一する。PNG などの JPEG 以外は JPEG へ変換して保存する。

設計の要点:

1. **コピーであって移動ではない**
   元の ``顔写真.*`` は各フォルダに残す。リネーム・トリミングの undo は
   ``顔写真.*`` が元の場所にある前提なので、移動すると取り消せなくなる。

2. **JPEG はそのままコピー、それ以外だけ変換**
   ``顔写真.jpg`` はトリミング済みで DPI 情報も持つため、再エンコードせず
   バイト列ごとコピーして無劣化で運ぶ。PNG 等は Pillow で JPEG へ変換する。

3. **再実行できる（冪等）**
   まとめ先に同名があれば上書きする。顔写真を選び直して再度まとめても、
   最新の 1 枚に更新されるだけで重複しない。

4. **出力名は事業者名のまま（元のファイル名を埋め込まない）**
   差し込み印刷側がこのファイル名を参照しているため、名前を変えると
   差し込みが壊れる。元のファイル名の追跡は、一つ手前の
   ``顔写真_<元の名前>.jpg`` と、台帳の ``source_name`` 列で成立している。
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from PIL import Image, ImageOps

from . import folder_scanner, ledger
from .constants import COLLECT_DIRNAME, COLLECT_JPEG_QUALITY

PathLike = Union[str, Path]

ProgressCallback = Callable[[int, int, str], None]

# まとめた結果は必ずこの拡張子に揃える（差し込み印刷側の扱いを単純にするため）。
COLLECT_SUFFIX = ".jpg"

# JPEG としてそのままコピーできる拡張子（再エンコードしない）。
_JPEG_SUFFIXES = {".jpg", ".jpeg"}


class _CancelLike:  # pragma: no cover - 型ヒント用
    def is_set(self) -> bool:  # noqa: D401
        ...


def collect_dir(base: PathLike, dest_dirname: str = COLLECT_DIRNAME) -> Path:
    """まとめ先フォルダのパスを返す（``<base>/差込用顔写真``）。"""
    return Path(base) / dest_dirname


def target_filename(business_name: str) -> str:
    """事業者名からまとめ先のファイル名（``<事業者名>.jpg``）を作る。"""
    return f"{business_name}{COLLECT_SUFFIX}"


def _save_as_jpeg(src: Path, dest: Path, quality: int = COLLECT_JPEG_QUALITY) -> None:
    """``src`` を JPEG に変換して ``dest`` に保存する（原子的に差し替え）。

    EXIF の回転を解決し、DPI 情報があれば引き継ぐ。透過 PNG など RGB 以外は
    RGB に変換してから保存する（JPEG は透過を持てないため）。
    """
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)
        dpi = img.info.get("dpi")
        rgb = img.convert("RGB")

        params: Dict[str, object] = {
            "quality": quality,
            "subsampling": 0,  # 色にじみを抑える（顔写真は肌の階調が要）
        }
        if dpi:
            params["dpi"] = dpi

        tmp = dest.with_name(dest.name + ".collecttmp")
        try:
            rgb.save(tmp, format="JPEG", **params)
            os.replace(str(tmp), str(dest))
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def _copy_one(src: Path, dest: Path) -> None:
    """1 枚をまとめ先へ運ぶ。JPEG はそのままコピー、それ以外は変換する。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() in _JPEG_SUFFIXES:
        # 無劣化で運ぶ（トリミング済み JPEG の DPI もそのまま残る）
        shutil.copy2(str(src), str(dest))
    else:
        _save_as_jpeg(src, dest)


def collect_face_photos(
    base: PathLike,
    folders: Optional[Sequence[PathLike]] = None,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[_CancelLike] = None,
    dest_dirname: str = COLLECT_DIRNAME,
) -> Dict[str, object]:
    """各事業者の ``顔写真.*`` を ``<base>/差込用顔写真/<事業者名>.jpg`` に集める。

    Parameters
    ----------
    base
        事業者フォルダが並んでいる親フォルダ。
    folders
        対象フォルダを明示する場合に渡す（省略時は ``base`` 直下を走査）。
        店舗名フォルダのパスを想定する。
    progress_cb
        ``(current, total, message)`` で進捗を通知する。
    cancel_event
        ``is_set()`` が真になった時点で中断する（それまでの分は残す）。

    Returns
    -------
    dict
        ``{"collected", "skipped", "failed", "total", "cancelled", "dest_dir",
        "collected_names", "batch_id", "ledger_path", "logged"}``。
        ``skipped`` は顔写真が無かったフォルダ数、
        ``failed`` は ``(事業者名, エラーメッセージ)`` のリスト。
    """
    base_path = Path(base)
    if folders is None:
        targets = folder_scanner.list_business_folders(base_path)
    else:
        targets = [Path(f) for f in folders]
    total = len(targets)

    dest_dir = collect_dir(base_path, dest_dirname)
    batch_id = ledger.new_batch_id()

    collected = 0
    skipped = 0
    failed: List[Tuple[str, str]] = []
    collected_names: List[str] = []
    cancelled = False
    log_rows: List[Dict[str, object]] = []
    ledger_path = ""
    logged = 0

    try:
        for i, folder in enumerate(targets, start=1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            name = folder.name
            try:
                src = folder_scanner.existing_target(folder)
                if src is None:
                    skipped += 1
                    log_rows.append(
                        ledger.build_row(
                            batch_id=batch_id,
                            event=ledger.EVENT_COLLECT,
                            folder_name=name,
                            result="skipped",
                            error="顔写真が見つかりません",
                        )
                    )
                else:
                    dest = dest_dir / target_filename(name)
                    _copy_one(src, dest)
                    collected += 1
                    collected_names.append(name)
                    # source_name に元の名前を含む「顔写真_<元の名前>.jpg」が入る。
                    # まとめ先のファイル名は事業者名なので、原本の追跡はここが担う。
                    log_rows.append(
                        ledger.build_row(
                            batch_id=batch_id,
                            event=ledger.EVENT_COLLECT,
                            folder_name=name,
                            original_name=folder_scanner.original_stem_from_target(src),
                            source_name=src.name,
                            collect_name=dest.name,
                            result="ok",
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - 個々の失敗は握って続行
                failed.append((name, str(exc)))
                log_rows.append(
                    ledger.build_row(
                        batch_id=batch_id,
                        event=ledger.EVENT_COLLECT,
                        folder_name=name,
                        result="failed",
                        error=str(exc),
                    )
                )
            if progress_cb is not None:
                progress_cb(i, total, f"{i}/{total} 件をまとめています… （{name}）")
    finally:
        # キャンセル・例外時も、済んだ分は必ず記録する
        if log_rows:
            try:
                written = ledger.append_rows(base_path, log_rows, batch_id=batch_id)
                ledger_path = str(written)
                logged = len(log_rows)
            except Exception as exc:  # noqa: BLE001
                # 台帳が書けなくてもまとめ自体は成功として扱う
                failed.append(
                    (str(ledger.ledger_path(base_path)), f"台帳の記録に失敗: {exc}")
                )

    return {
        "collected": collected,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "cancelled": cancelled,
        "dest_dir": str(dest_dir),
        "collected_names": collected_names,
        "batch_id": batch_id,
        "ledger_path": ledger_path,
        "logged": logged,
    }
