"""ファイルのリネーム・トリミングと、その取り消し（GUI 非依存）。

store-sorter の file_ops と同じ作法に揃える:
個々の失敗は握って続行し、``{"...", "failed": [(パス, メッセージ)]}`` を返す。

【重要】キャンセル・例外が起きても、成功した分は必ず履歴に残す（try/finally）。
記録に失敗すると「元に戻せないファイル」が生まれ、取り返しがつかなくなる。

【重要】トリミングは画素を書き換える不可逆操作なので、リネームと違って
「名前を戻せば元通り」にはならない。原本を ``_トリミング前/`` に退避してから
上書きし、履歴にその退避先を残すことで undo を成立させている。
退避に失敗した場合はトリミングを実行しない（元に戻せない状態を作らない）。
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from . import cropping, journal
from .constants import BACKUP_DIRNAME, TARGET_STEM
from .models import Candidate, FolderResult, FolderStatus

PathLike = Union[str, Path]

ProgressCallback = Callable[[int, int, str], None]


class _CancelLike:  # pragma: no cover - 型ヒント用
    def is_set(self) -> bool:  # noqa: D401
        ...


def unique_destination(dest_dir: Path, filename: str) -> Path:
    """移動先で同名衝突する場合に連番を付けた一意なパスを返す。

    store-sorter の file_ops.unique_destination と同じ挙動。
    """
    target = dest_dir / filename
    if not target.exists():
        return target
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    i = 1
    while True:
        candidate = dest_dir / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1


def target_name_for(src: Path) -> str:
    """リネーム後のファイル名を返す（拡張子は小文字で維持）。"""
    return f"{TARGET_STEM}{src.suffix.lower()}"


def plan_renames(results: Sequence[FolderResult]) -> List[Tuple[Path, Path]]:
    """確定済みの結果から ``(元パス, リネーム先パス)`` の一覧を作る。

    - 選択されていない行、処理済み・画像なしの行は除外する。
    - 既に ``顔写真.*`` という名前のファイルはスキップする（冪等）。
    - リネーム先が既に存在する場合は連番を付ける。
    """
    plans: List[Tuple[Path, Path]] = []
    for result in results:
        if not result.is_actionable or result.chosen is None:
            continue
        src = Path(result.chosen)
        if src.stem == TARGET_STEM:
            # 既に目的の名前になっている（再実行時）
            continue
        # 同一バッチ内での衝突も考慮し、計画済みの宛先も既存扱いにする
        planned = {dst for _, dst in plans}
        dest = unique_destination(src.parent, target_name_for(src))
        while dest in planned:
            stem, suffix = dest.stem, dest.suffix
            dest = src.parent / f"{stem}_x{suffix}"
        plans.append((src, dest))
    return plans


def chosen_candidate(result: FolderResult) -> Optional[Candidate]:
    """選択された写真に対応する候補（＝顔の位置を持つ）を返す。

    手動で選び直された場合、その画像の候補にも顔矩形が入っていることがある
    （顔は検出できたがスコアが伸びなかった、というケース）。見つからない場合は
    ``None`` を返し、トリミング側は中央基準にフォールバックする。
    """
    if result.chosen is None:
        return None
    for candidate in result.candidates:
        if candidate.path == result.chosen:
            return candidate
    return None


def backup_path_for(src: Path) -> Path:
    """原本の退避先を返す（``<フォルダ>/_トリミング前/<元のファイル名>``）。"""
    return src.parent / BACKUP_DIRNAME / src.name


# ------------------------------------------------------------------
# 実行
# ------------------------------------------------------------------


def _new_batch_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def commit_renames(
    results: Sequence[FolderResult],
    base_dir: PathLike,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[_CancelLike] = None,
    crop: bool = True,
) -> Dict[str, object]:
    """選択された写真を ``顔写真.<拡張子>`` にリネームし、履歴に記録する。

    ``crop`` が真の場合は、リネーム後に顔が中央へ来るよう縦 4cm × 横 3cm
    （3:4）へ切り出す。原本は ``_トリミング前/`` に退避してから上書きするため、
    ``undo_batch`` で画素ごと元に戻せる。

    トリミングだけが失敗した場合もリネーム自体は成功として扱い、``failed`` に
    理由を積む（リネームは済んでいるので、履歴には必ず残す必要がある）。

    Returns
    -------
    dict
        ``{"renamed", "cropped", "skipped", "failed", "total", "cancelled",
        "batch_id"}``。``failed`` は ``(ファイルパス, エラーメッセージ)`` のリスト。
    """
    base = Path(base_dir)
    plans = plan_renames(results)
    total = len(plans)

    # 選択された写真 → 顔の位置。トリミングの基準に使う。
    faces = {
        Path(r.chosen): chosen_candidate(r)
        for r in results
        if r.chosen is not None
    }

    renamed = 0
    cropped = 0
    skipped = 0
    failed: List[Tuple[str, str]] = []
    cancelled = False
    batch_id = _new_batch_id()
    entries: List[journal.JournalEntry] = []

    try:
        for i, (src, dest) in enumerate(plans, start=1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            try:
                if not src.exists():
                    skipped += 1
                else:
                    # 宛先が実行直前に埋まっていた場合に備えて取り直す
                    if dest.exists():
                        dest = unique_destination(src.parent, target_name_for(src))
                    src.rename(dest)
                    renamed += 1
                    try:
                        folder_rel = str(src.parent.relative_to(base))
                    except ValueError:
                        folder_rel = str(src.parent)

                    backup_rel = ""
                    if crop:
                        # リネームは済んでいるので、ここで失敗しても
                        # 履歴には必ず残す（下の entries.append は必ず通る）
                        try:
                            backup_rel = _crop_in_place(dest, faces.get(src))
                            cropped += 1
                        except Exception as exc:  # noqa: BLE001
                            failed.append(
                                (str(dest), f"トリミングに失敗（リネームは完了）: {exc}")
                            )

                    entries.append(
                        journal.JournalEntry(
                            folder=folder_rel,
                            original=src.name,
                            renamed=dest.name,
                            backup=backup_rel,
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - 個々の失敗は握って続行
                failed.append((str(src), str(exc)))
            if progress_cb is not None:
                action = "リネーム・トリミング中" if crop else "リネーム中"
                progress_cb(i, total, f"{i}/{total} 件を{action}… （{src.parent.name}）")
    finally:
        # キャンセル・例外時も、成功した分は必ず記録する（undo 不能を防ぐ）
        if entries:
            try:
                journal.append_batch(
                    base,
                    journal.JournalBatch(
                        batch_id=batch_id,
                        created_at=datetime.now().isoformat(timespec="seconds"),
                        base_dir=str(base),
                        entries=entries,
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                failed.append((str(journal.journal_path(base)), f"履歴の保存に失敗: {exc}"))

    return {
        "renamed": renamed,
        "cropped": cropped,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "cancelled": cancelled,
        "batch_id": batch_id if entries else "",
    }


def _crop_in_place(target: Path, candidate: Optional[Candidate]) -> str:
    """``target`` を証明写真サイズに切り出して上書きし、退避先の相対パスを返す。

    原本の退避に失敗した場合は、トリミングを実行せずに例外を投げる。
    「元に戻せないまま画素を書き換える」状態を作らないための順序であり、
    ここを入れ替えてはいけない。
    """
    backup = backup_path_for(target)
    backup.parent.mkdir(parents=True, exist_ok=True)
    if backup.exists():
        backup = unique_destination(backup.parent, backup.name)
    # copy2 でタイムスタンプごと退避（失敗すればここで例外＝画素は無傷）
    shutil.copy2(str(target), str(backup))

    face = candidate.face if candidate is not None else None
    source_shape = candidate.source_shape if candidate is not None else None
    cropping.crop_to_id_photo(
        target, face=face, source_shape=source_shape
    )
    return str(backup.relative_to(target.parent))


def _prune_backup_dir(folder: Path) -> None:
    """空になった退避フォルダを削除する（失敗しても無視する）。"""
    try:
        if folder.name == BACKUP_DIRNAME and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass


def undo_batch(
    base: PathLike,
    batch_id: Optional[str] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> Dict[str, object]:
    """リネームを元のファイル名に戻す。

    ``batch_id`` を省略した場合は最新のバッチを対象にする。
    全件が成功した場合のみ、そのバッチを履歴から削除する。
    """
    base_path = Path(base)
    batches = journal.load_batches(base_path)
    if not batches:
        return {
            "restored": 0,
            "skipped": 0,
            "failed": [],
            "total": 0,
            "batch_id": "",
            "message": "元に戻せる履歴がありません。",
        }

    if batch_id:
        target = next((b for b in batches if b.batch_id == batch_id), None)
    else:
        target = batches[-1]
    if target is None:
        return {
            "restored": 0,
            "skipped": 0,
            "failed": [],
            "total": 0,
            "batch_id": batch_id or "",
            "message": "指定された履歴が見つかりません。",
        }

    total = len(target.entries)
    restored = 0
    skipped = 0
    failed: List[Tuple[str, str]] = []

    for i, entry in enumerate(target.entries, start=1):
        folder = base_path / entry.folder
        current = folder / entry.renamed
        original = folder / entry.original
        backup = folder / entry.backup if entry.backup else None
        try:
            if not current.exists():
                skipped += 1
            elif original.exists():
                failed.append(
                    (str(current), f"元の名前「{entry.original}」が既に使われています")
                )
            elif backup is not None and backup.exists():
                # トリミング済み: 切り出した方を捨て、退避した原本を元の名前で戻す。
                # 名前を戻すだけでは画素が切り出されたままになるため、
                # 原本の復元を優先する。
                current.unlink()
                backup.rename(original)
                _prune_backup_dir(backup.parent)
                restored += 1
            elif backup is not None:
                failed.append(
                    (
                        str(current),
                        f"トリミング前の原本「{entry.backup}」が見つかりません",
                    )
                )
            else:
                # リネームのみ（トリミング無し・旧バージョンの履歴）
                current.rename(original)
                restored += 1
        except Exception as exc:  # noqa: BLE001
            failed.append((str(current), str(exc)))
        if progress_cb is not None:
            progress_cb(i, total, f"{i}/{total} 件を元に戻しています…")

    if not failed:
        journal.remove_batch(base_path, target.batch_id)

    return {
        "restored": restored,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "batch_id": target.batch_id,
        "message": "",
    }
