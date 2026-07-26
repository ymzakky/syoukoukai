"""ファイルのリネーム・トリミングと、その取り消し（GUI 非依存）。

store-sorter の file_ops と同じ作法に揃える:
個々の失敗は握って続行し、``{"...", "failed": [(パス, メッセージ)]}`` を返す。

【重要】リネーム後の名前は ``顔写真_<元のファイル名>`` で、元の名前を捨てない。
元の名前を残すのは、store-sorter が誤った事業者フォルダへ振り分けていた場合に
「フォルダ名」と「元の名前から抽出した店舗名」の食い違いとして検出するため
（verify.py）。ここで名前を潰すと、その検証手段が失われる。

【重要】履歴 JSON（journal）と台帳（ledger）は役割が違う。
履歴は undo のための作業状態で、取り消しが全件成功するとバッチごと消える。
台帳は消さない記録で、取り消した事実も行として残す。両方に書くこと。

【重要】キャンセル・例外が起きても、成功した分は必ず履歴に残す（try/finally）。
記録に失敗すると「元に戻せないファイル」が生まれ、取り返しがつかなくなる。

【重要】トリミングは画素を書き換える不可逆操作なので、リネームと違って
「名前を戻せば元通り」にはならない。原本を ``_トリミング前/`` に退避してから
上書きし、履歴にその退避先を残すことで undo を成立させている。
退避に失敗した場合はトリミングを実行しない（元に戻せない状態を作らない）。
"""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from . import cropping, folder_scanner, journal, ledger
from .constants import (
    BACKUP_DIRNAME,
    MAX_ORIGINAL_STEM_LEN,
    MAX_PATH_BUDGET,
    TARGET_SEPARATOR,
    TARGET_STEM,
)
from .models import Candidate, FolderResult, FolderStatus

# Windows で使用できないファイル名文字＋制御文字（store-sorter の file_ops と同一）
_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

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


def _sanitize_stem(stem: str) -> str:
    """ファイル名に埋め込めるよう、使えない文字を除く。

    元は実在するファイル名なので通常は無害だが、外部から持ち込まれた名前に
    備えた防御。store-sorter の sanitize_folder_name と同じ考え方。

    末尾の「.」と空白も落とす。Windows はファイル名末尾のこれらを黙って
    削るため、残すと「計画した名前」と「実際にできる名前」がずれ、
    履歴に記録した名前のファイルが存在しない＝undo できない状態になる。
    """
    return _INVALID_CHARS.sub("_", stem).strip().rstrip(". ")


def embedded_stem_for(src: Path, budget: int = MAX_ORIGINAL_STEM_LEN) -> str:
    """ファイル名に埋め込む「元の名前」を返す（長すぎる場合は切り詰める）。

    切り詰めた場合でも、フル名は台帳（ledger.py）の ``original_name`` に残す。
    ファイル名は目視用、台帳が正の記録、という役割分担にしている。

    切り詰めで末尾が「.」や空白になることがあるので、切ったあとに
    もう一度整える（Windows がそれらを黙って削るため）。
    """
    return _sanitize_stem(_sanitize_stem(src.stem)[: max(0, budget)])


def target_name_for(src: Path, budget: int = MAX_ORIGINAL_STEM_LEN) -> str:
    """リネーム後のファイル名を返す（拡張子は小文字で維持）。

    ``顔写真_<元のファイル名の stem>.<拡張子>`` という形にして、元の名前を
    残す。これにより「フォルダ名」と「元の名前から抽出した店舗名」の
    食い違いを、後からファイルシステムだけで検出できる。

    元の名前が空になってしまう場合（記号だけの名前など）は、旧来どおり
    ``顔写真.<拡張子>`` にフォールバックする。
    """
    suffix = src.suffix.lower()
    stem = embedded_stem_for(src, budget)
    if not stem:
        return f"{TARGET_STEM}{suffix}"
    return f"{TARGET_STEM}{TARGET_SEPARATOR}{stem}{suffix}"


def _fit_path_length(
    dest_dir: Path, src: Path, budget: int = MAX_PATH_BUDGET
) -> Tuple[Path, str]:
    """MAX_PATH に収まるリネーム先と、実際に埋め込んだ stem を返す。

    元の名前は多くが「<店舗名>_<連番>」なので、事業者名がフォルダ名と二重に
    入る。日本語名が長いと Windows の 260 文字制限に達してリネームが失敗する
    ため、収まるまで埋め込む stem を削る。

    削っても収まらない場合（フォルダのパス自体が長い）は、元の名前を諦めて
    ``顔写真.<拡張子>`` を返す。リネームが失敗するよりは名前を落とす方がよい。
    """
    allowance = MAX_ORIGINAL_STEM_LEN
    while allowance > 0:
        dest = dest_dir / target_name_for(src, allowance)
        if len(str(dest)) <= budget:
            return dest, embedded_stem_for(src, allowance)
        allowance -= 4
    return dest_dir / f"{TARGET_STEM}{src.suffix.lower()}", ""


def plan_renames(results: Sequence[FolderResult]) -> List[Tuple[Path, Path]]:
    """確定済みの結果から ``(元パス, リネーム先パス)`` の一覧を作る。

    - 選択されていない行、処理済み・画像なしの行は除外する。
    - 既にリネーム済みの名前（``顔写真.*`` / ``顔写真_*.*``）はスキップする（冪等）。
    - リネーム先が既に存在する場合は連番を付ける。

    元の名前を埋め込む現行形式では、同じフォルダに同名ファイルは存在し得ない
    ので通常は衝突しない。衝突するのは (a) 旧形式で処理済みのフォルダ、
    (b) 元の名前を切り詰めた結果ぶつかった場合、の 2 つだけ。
    """
    plans: List[Tuple[Path, Path]] = []
    for result in results:
        if not result.is_actionable or result.chosen is None:
            continue
        src = Path(result.chosen)
        if folder_scanner.is_target_name(src):
            # 既に目的の名前になっている（再実行時。新旧どちらの形式でも）
            continue
        fitted, _stem = _fit_path_length(src.parent, src)
        # 同一バッチ内での衝突も考慮し、計画済みの宛先も既存扱いにする
        planned = {dst for _, dst in plans}
        dest = unique_destination(src.parent, fitted.name)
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


def backup_path_for(folder: Path, name: str) -> Path:
    """原本の退避先を返す（``<フォルダ>/_トリミング前/<元のファイル名>``）。

    ``name`` には**リネーム前の**ファイル名を渡す。以前はリネーム後のパスから
    導いていたため、退避先が ``_トリミング前/顔写真.jpg`` になり、
    「原本を元の名前で退避する」という仕様と食い違っていた。

    なお undo は履歴に記録された退避先の実値を読むので、この変更は
    旧バージョンが書いた履歴の取り消しには影響しない。
    """
    return folder / BACKUP_DIRNAME / name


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
    """選択された写真を ``顔写真_<元の名前>.<拡張子>`` にリネームし、記録する。

    ``crop`` が真の場合は、リネーム後に顔が中央へ来るよう縦 4cm × 横 3cm
    （3:4）へ切り出す。原本は ``_トリミング前/`` に退避してから上書きするため、
    ``undo_batch`` で画素ごと元に戻せる。

    トリミングだけが失敗した場合もリネーム自体は成功として扱い、``failed`` に
    理由を積む（リネームは済んでいるので、履歴には必ず残す必要がある）。

    記録先は 2 つある。**履歴**（undo 用・取り消すと消える）と、
    **台帳**（消さない記録・元の名前を最後まで残す）。両方に書く。

    Returns
    -------
    dict
        ``{"renamed", "cropped", "skipped", "failed", "total", "cancelled",
        "batch_id", "ledger_path", "logged"}``。
        ``failed`` は ``(ファイルパス, エラーメッセージ)`` のリスト。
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
    log_rows: List[Dict[str, object]] = []
    ledger_path = ""
    logged = 0

    try:
        for i, (src, dest) in enumerate(plans, start=1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            folder_name = src.parent.name
            try:
                if not src.exists():
                    skipped += 1
                    log_rows.append(
                        ledger.build_row(
                            batch_id=batch_id,
                            event=ledger.EVENT_RENAME,
                            folder_name=folder_name,
                            original_name=src.name,
                            result="skipped",
                            error="元のファイルが見つかりません",
                        )
                    )
                else:
                    # 宛先が実行直前に埋まっていた場合に備えて取り直す
                    if dest.exists():
                        dest = unique_destination(src.parent, dest.name)
                    original_name = src.name
                    src.rename(dest)
                    renamed += 1
                    try:
                        folder_rel = str(src.parent.relative_to(base))
                    except ValueError:
                        folder_rel = str(src.parent)

                    backup_rel = ""
                    crop_error = ""
                    did_crop = False
                    if crop:
                        # リネームは済んでいるので、ここで失敗しても
                        # 履歴には必ず残す（下の entries.append は必ず通る）
                        try:
                            backup_rel = _crop_in_place(
                                dest, faces.get(src), original_name
                            )
                            cropped += 1
                            did_crop = True
                        except Exception as exc:  # noqa: BLE001
                            crop_error = f"トリミングに失敗（リネームは完了）: {exc}"
                            failed.append((str(dest), crop_error))

                    entries.append(
                        journal.JournalEntry(
                            folder=folder_rel,
                            original=original_name,
                            renamed=dest.name,
                            backup=backup_rel,
                        )
                    )
                    # 台帳には切り詰め前のフル名を残す（ファイル名は切り詰まりうる）
                    embedded = folder_scanner.original_stem_from_target(dest)
                    log_rows.append(
                        ledger.build_row(
                            batch_id=batch_id,
                            event=ledger.EVENT_RENAME,
                            folder_name=folder_name,
                            original_name=original_name,
                            renamed_name=dest.name,
                            embedded_stem=embedded,
                            truncated=embedded != Path(original_name).stem,
                            cropped=did_crop,
                            backup_name=backup_rel,
                            result="ok" if not crop_error else "failed",
                            error=crop_error,
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - 個々の失敗は握って続行
                failed.append((str(src), str(exc)))
                log_rows.append(
                    ledger.build_row(
                        batch_id=batch_id,
                        event=ledger.EVENT_RENAME,
                        folder_name=folder_name,
                        original_name=src.name,
                        result="failed",
                        error=str(exc),
                    )
                )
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
        if log_rows:
            try:
                written = ledger.append_rows(base, log_rows, batch_id=batch_id)
                ledger_path = str(written)
                logged = len(log_rows)
            except Exception as exc:  # noqa: BLE001
                # 台帳が書けなくてもリネーム自体は成功として扱う
                failed.append(
                    (str(ledger.ledger_path(base)), f"台帳の記録に失敗: {exc}")
                )

    return {
        "renamed": renamed,
        "cropped": cropped,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "cancelled": cancelled,
        "batch_id": batch_id if entries else "",
        "ledger_path": ledger_path,
        "logged": logged,
    }


def _crop_in_place(
    target: Path, candidate: Optional[Candidate], original_name: str
) -> str:
    """``target`` を証明写真サイズに切り出して上書きし、退避先の相対パスを返す。

    原本の退避に失敗した場合は、トリミングを実行せずに例外を投げる。
    「元に戻せないまま画素を書き換える」状態を作らないための順序であり、
    ここを入れ替えてはいけない。

    ``original_name`` は**リネーム前の**ファイル名。退避した原本は元の名前で
    残すため、トリミング前の写真を人が見て判別できる。
    """
    backup = backup_path_for(target.parent, original_name)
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

    【重要】履歴からバッチを消す前に、台帳へ ``event=undo`` の行を追記する。
    履歴は取り消しで消えるので、それだけに頼ると「一度リネームして戻した」
    という事実と元のファイル名が失われる。台帳が唯一の残る記録になる。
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
    log_rows: List[Dict[str, object]] = []
    ledger_path = ""
    logged = 0

    def _log(entry: journal.JournalEntry, result: str, error: str = "") -> None:
        log_rows.append(
            ledger.build_row(
                batch_id=target.batch_id,
                event=ledger.EVENT_UNDO,
                folder_name=Path(entry.folder).name or entry.folder,
                original_name=entry.original,
                renamed_name=entry.renamed,
                backup_name=entry.backup,
                result=result,
                error=error,
            )
        )

    try:
        for i, entry in enumerate(target.entries, start=1):
            folder = base_path / entry.folder
            current = folder / entry.renamed
            original = folder / entry.original
            backup = folder / entry.backup if entry.backup else None
            try:
                if not current.exists():
                    skipped += 1
                    _log(entry, "skipped", "戻す対象が見つかりません")
                elif original.exists():
                    msg = f"元の名前「{entry.original}」が既に使われています"
                    failed.append((str(current), msg))
                    _log(entry, "failed", msg)
                elif backup is not None and backup.exists():
                    # トリミング済み: 切り出した方を捨て、退避した原本を元の名前で戻す。
                    # 名前を戻すだけでは画素が切り出されたままになるため、
                    # 原本の復元を優先する。
                    current.unlink()
                    backup.rename(original)
                    _prune_backup_dir(backup.parent)
                    restored += 1
                    _log(entry, "ok")
                elif backup is not None:
                    msg = f"トリミング前の原本「{entry.backup}」が見つかりません"
                    failed.append((str(current), msg))
                    _log(entry, "failed", msg)
                else:
                    # リネームのみ（トリミング無し・旧バージョンの履歴）
                    current.rename(original)
                    restored += 1
                    _log(entry, "ok")
            except Exception as exc:  # noqa: BLE001
                failed.append((str(current), str(exc)))
                _log(entry, "failed", str(exc))
            if progress_cb is not None:
                progress_cb(i, total, f"{i}/{total} 件を元に戻しています…")
    finally:
        # 履歴からバッチを消す前に必ず台帳へ残す（元の名前を失わないため）
        if log_rows:
            try:
                written = ledger.append_rows(
                    base_path, log_rows, batch_id=target.batch_id
                )
                ledger_path = str(written)
                logged = len(log_rows)
            except Exception as exc:  # noqa: BLE001
                failed.append(
                    (str(ledger.ledger_path(base_path)), f"台帳の記録に失敗: {exc}")
                )

    if not failed:
        journal.remove_batch(base_path, target.batch_id)

    return {
        "restored": restored,
        "skipped": skipped,
        "failed": failed,
        "total": total,
        "batch_id": target.batch_id,
        "message": "",
        "ledger_path": ledger_path,
        "logged": logged,
    }
