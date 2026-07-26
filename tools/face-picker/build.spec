# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller ビルド設定。
#   pyinstaller build.spec
# を Windows 上で実行すると dist/顔写真ピッカー.exe が生成されます。

from PyInstaller.utils.hooks import collect_data_files

block_cipher = None

# opencv-python 4.x に同梱されている Haar カスケード XML を明示的に取り込む。
# PyInstaller は cv2/data/ を自動収集しないことがあり、収集し損ねると
# 「開発環境では動くのに exe だけ顔検出できない」状態になる。
cascade_datas = collect_data_files("cv2", includes=["**/haarcascade_*.xml"])


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=cascade_datas,
    hiddenimports=[
        'PIL._tkinter_finder',
        # 比較マスタ（Excel）読み込み。master_check 内で遅延 import しているため
        # PyInstaller の静的解析だけでは拾えないことがある。明示して取りこぼしを防ぐ。
        'openpyxl',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # cv2 が引きずりがちな重量級モジュールを除外して exe を小さくする
        'matplotlib',
        'scipy',
        'pandas',
        'IPython',
        'pytest',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='顔写真ピッカー',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # windowed（コンソール非表示）
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
