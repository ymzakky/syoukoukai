"""Haar カスケードの解決とロード（GUI 非依存）。

【重要 1】opencv-python 5.0 以降では、Haar カスケードの XML
（haarcascade_frontalface_default.xml 等）がパッケージから削除された。
5 系では ``cv2.data.haarcascades`` が空になり顔検出が一切できないため、
requirements.txt で 4 系に固定している。

万一 5 系が入った環境で起動された場合に「なぜ動かないのか」が
利用者に伝わるよう、再インストール手順を含む日本語メッセージを送出する。

【重要 2】``cv2.CascadeClassifier(path)`` は、パスに日本語（非 ASCII）が
含まれると XML を開けず、例外を出さずに ``empty() == True`` を返す。
本リポジトリは ``C:\\dev\\商工会議所\\...`` 配下に置かれているため、
そのまま渡すと顔検出が動かない（cv2.imread と同じ制約）。
そこで XML を Python 側で読み込み、``FileStorage`` のメモリモード経由で
渡すことでこれを回避する。
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

# カスケードのファイル名
CASCADE_FRONTAL_DEFAULT = "haarcascade_frontalface_default.xml"
CASCADE_FRONTAL_ALT2 = "haarcascade_frontalface_alt2.xml"
CASCADE_PROFILE = "haarcascade_profileface.xml"
CASCADE_EYE = "haarcascade_eye.xml"


class CascadeUnavailableError(RuntimeError):
    """顔検出用のカスケード XML が見つからない／読み込めない場合に送出する。"""


# ------------------------------------------------------------------
# 探索
# ------------------------------------------------------------------


def _candidate_dirs() -> List[Path]:
    """カスケード XML を探すディレクトリを優先順に返す。"""
    dirs: List[Path] = []

    # 1. opencv-python 4.x に同梱されている場所
    try:
        import cv2

        data_dir = getattr(getattr(cv2, "data", None), "haarcascades", None)
        if data_dir:
            dirs.append(Path(data_dir))
    except Exception:  # noqa: BLE001 - cv2 未導入でも探索は続ける
        pass

    # 2. PyInstaller で固めた場合の展開先
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        dirs.append(base / "cv2" / "data")
        dirs.append(base / "haarcascades")

    # 3. exe / スクリプトと同じ場所に置かれた予備
    try:
        if getattr(sys, "frozen", False):
            app_base = Path(sys.executable).resolve().parent
        else:
            app_base = Path(__file__).resolve().parent.parent
        dirs.append(app_base / "haarcascades")
    except Exception:  # noqa: BLE001
        pass

    return dirs


def find_cascade_file(name: str) -> Optional[Path]:
    """カスケード XML を探して最初に見つかったパスを返す。無ければ ``None``。"""
    for directory in _candidate_dirs():
        try:
            path = directory / name
            if path.is_file():
                return path
        except Exception:  # noqa: BLE001
            continue
    return None


def _unavailable_message(name: str) -> str:
    """利用者向けの日本語エラーメッセージを組み立てる。"""
    try:
        import cv2

        version = cv2.__version__
    except Exception:  # noqa: BLE001
        version = "不明（opencv-python が読み込めません）"

    return (
        f"顔検出用のデータファイル（{name}）が見つかりません。\n\n"
        "opencv-python 5.0 以降では、このファイルがパッケージから削除されました。\n"
        "以下のコマンドで 4 系を再インストールしてください:\n\n"
        '    pip install "opencv-python>=4.8,<5"\n\n'
        f"（現在のバージョン: {version}）"
    )


# ------------------------------------------------------------------
# ロード
# ------------------------------------------------------------------


def _read_cascade(path: Path):
    """XML を読み込んで ``CascadeClassifier`` を返す。失敗時は ``None``。

    日本語パス対策として、まず Python 側でテキストを読み、
    ``FileStorage`` のメモリモードで渡す。この経路が使えない場合のみ、
    パスを直接渡す従来の方法にフォールバックする。
    """
    import cv2

    try:
        text = path.read_text(encoding="utf-8")
        storage = cv2.FileStorage(
            text, cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY
        )
        cascade = cv2.CascadeClassifier()
        cascade.read(storage.getFirstTopLevelNode())
        if not cascade.empty():
            return cascade
    except Exception:  # noqa: BLE001 - フォールバックに進む
        pass

    try:
        cascade = cv2.CascadeClassifier(str(path))
        if not cascade.empty():
            return cascade
    except Exception:  # noqa: BLE001
        pass
    return None


@lru_cache(maxsize=8)
def load_cascade(name: str):
    """カスケードを読み込んで返す（結果はキャッシュされる）。

    Raises
    ------
    CascadeUnavailableError
        XML が見つからない、または読み込めなかった場合。
    """
    path = find_cascade_file(name)
    if path is None:
        raise CascadeUnavailableError(_unavailable_message(name))

    cascade = _read_cascade(path)
    if cascade is None:
        raise CascadeUnavailableError(
            f"顔検出用のデータファイルを読み込めませんでした:\n{path}\n\n"
            "ファイルが破損しているか、パスに使用できない文字が含まれています。\n"
            'pip install --force-reinstall "opencv-python>=4.8,<5" をお試しください。'
        )
    return cascade


def load_optional_cascade(name: str):
    """カスケードを読み込む。失敗しても例外にせず ``None`` を返す。

    目・横顔のカスケードは加点用途であり、無くても顔検出自体は成立するため、
    これらの欠落でツール全体を止めないようにする。
    """
    try:
        return load_cascade(name)
    except Exception:  # noqa: BLE001
        return None


def preflight_check() -> Optional[str]:
    """起動時の事前チェック。問題があれば日本語メッセージを、無ければ ``None`` を返す。"""
    try:
        import cv2  # noqa: F401
    except Exception:  # noqa: BLE001
        return (
            "OpenCV（opencv-python）が読み込めません。\n"
            'pip install "opencv-python>=4.8,<5" を実行してください。'
        )
    try:
        load_cascade(CASCADE_FRONTAL_DEFAULT)
    except CascadeUnavailableError as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001
        return f"顔検出の初期化に失敗しました:\n{exc}"
    return None
