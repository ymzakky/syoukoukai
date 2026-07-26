"""配布用フォルダ（zip）を作る。

スマート アプリ コントロール（SAC）が有効な端末では PyInstaller 製の .exe を
実行できないため、**署名済みの python.exe ごと配布する**のが確実な方法になる。
このスクリプトは、担当者に渡すフォルダ一式を組み立てて zip にまとめる。

使い方::

    .venv\\Scripts\\python.exe scripts\\make_dist.py

``dist_portable/顔写真ピッカー/`` と、その zip が生成される。

【注意】``.venv`` をそのままコピーすると、開発用パッケージ（PyInstaller 等）に
Windows のパス長上限 260 文字を超えるファイルが含まれ、コピーが途中で失敗する。
実行に不要なものは除外している。
"""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = ROOT / "dist_portable"
APP_NAME = "顔写真ピッカー"

# 配布に含めるもの（アプリ本体）
# scripts/_launch_error.txt は、起動に失敗したときに bat が読む日本語メッセージ。
# bat 自体は ASCII のみで書く方針のため、これが無いと英語表示だけになる。
INCLUDE = [
    "main.py",
    "face_picker",
    "顔写真ピッカーを起動.bat",
    "manual.html",
    "scripts/_launch_error.txt",
]

# .venv 内で実行に不要なもの（パス長超過と肥大化の原因）
VENV_EXCLUDE_DIRS = {
    "__pycache__",
    "PyInstaller",
    "_pyinstaller_hooks_contrib",
    "pyinstaller",
    "pytest",
    "_pytest",
    "pluggy",
    "iniconfig",
    "setuptools",
    "pip",
    "wheel",
    "pkg_resources",
}


def _ignore(dir_path: str, names: list) -> set:
    """コピー対象から外すものを判定する。"""
    skip = set()
    for name in names:
        if name in VENV_EXCLUDE_DIRS:
            skip.add(name)
        elif name.endswith((".pyc", ".pyo")):
            skip.add(name)
        elif name.endswith(".dist-info") and any(
            name.startswith(p) for p in ("PyInstaller", "pytest", "pip", "setuptools")
        ):
            skip.add(name)
    return skip


def build() -> Path:
    dest = OUT_ROOT / APP_NAME
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    for item in INCLUDE:
        src = ROOT / item
        if not src.exists():
            print(f"  [警告] 見つかりません: {item}")
            continue
        target = dest / item
        if src.is_dir():
            shutil.copytree(src, target, ignore=_ignore)
        else:
            # "scripts/_launch_error.txt" のような入れ子も扱えるようにする
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        print(f"  追加: {item}")

    venv_src = ROOT / ".venv"
    if not venv_src.exists():
        print("  [エラー] .venv がありません。先に環境を作ってください。")
        sys.exit(1)
    print("  追加: .venv （実行に必要な分だけ）…")
    shutil.copytree(venv_src, dest / ".venv", ignore=_ignore)

    return dest


def make_zip(folder: Path) -> Path:
    zip_path = folder.parent / f"{folder.name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in folder.rglob("*"):
            if path.is_file():
                zf.write(path, folder.name + "/" + str(path.relative_to(folder)))
    return zip_path


def main() -> None:
    print("配布用フォルダを作成しています…")
    dest = build()

    total = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    print(f"\nフォルダ: {dest}")
    print(f"サイズ: {total / 1024 / 1024:.1f} MB")

    print("\nzip にまとめています…")
    zip_path = make_zip(dest)
    print(f"zip: {zip_path}（{zip_path.stat().st_size / 1024 / 1024:.1f} MB）")

    print(
        "\n配布手順:\n"
        f"  1. {zip_path.name} を担当者に渡す\n"
        "  2. 受け取った側は zip を展開する（展開せずに実行しないこと）\n"
        "  3. フォルダ内の「顔写真ピッカーを起動.bat」をダブルクリック"
    )


if __name__ == "__main__":
    main()
