"""verify_ledger.py（CLI）のテスト。

スクリプトは tools/scripts/ にあり配布物には含まれないが、
「誤りを検知する」という要件の実行部分なので動作を保証しておく。
"""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

import pytest
from PIL import Image

SCRIPT = (
    Path(__file__).resolve().parent.parent.parent / "scripts" / "verify_ledger.py"
)


@pytest.fixture(scope="module")
def cli():
    """スクリプトをモジュールとして読み込む。"""
    if not SCRIPT.exists():  # pragma: no cover
        pytest.skip(f"{SCRIPT} が見つかりません")
    spec = importlib.util.spec_from_file_location("verify_ledger", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["verify_ledger"] = module
    spec.loader.exec_module(module)
    return module


def _img(path, size=(20, 20)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 200, 200)).save(path)
    return path


def test_clean_data_exits_zero(cli, tmp_path, capsys):
    for name in ["A店", "B店"]:
        _img(tmp_path / name / f"顔写真_{name}_01.jpg")

    code = cli.main([str(tmp_path), "--no-output"])
    assert code == 0
    assert "異常 0 件" in capsys.readouterr().out


def test_misfiled_photo_exits_one(cli, tmp_path, capsys):
    """別の店の写真を仕込むと異常として検出し、終了コード 1 を返す。"""
    _img(tmp_path / "A店" / "顔写真_A店_01.jpg")
    _img(tmp_path / "B店" / "顔写真_A店_02.jpg")  # ← B店に A店 の写真

    code = cli.main([str(tmp_path), "--no-output"])
    out = capsys.readouterr().out

    assert code == 1
    assert "E1" in out
    assert "B店" in out


def test_works_without_ledger(cli, tmp_path):
    """台帳が無くてもファイルだけで検査できること。"""
    _img(tmp_path / "A店" / "顔写真_B店_01.jpg")
    assert not (tmp_path / "_顔写真台帳.csv").exists()
    assert cli.main([str(tmp_path), "--no-output"]) == 1


def test_writes_result_csv(cli, tmp_path):
    """検証結果が Excel で開ける CSV（BOM 付き）で残ること。"""
    _img(tmp_path / "A店" / "顔写真_B店_01.jpg")
    cli.main([str(tmp_path)])

    path = tmp_path / cli.RESULT_FILENAME
    assert path.exists()
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")

    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert any(r["code"] == "E1" for r in rows)


def test_unprocessed_folder_is_warning_not_error(cli, tmp_path):
    """未処理は「要確認」であって異常ではない（終了コード 0）。"""
    _img(tmp_path / "A店" / "まだの写真.jpg")
    assert cli.main([str(tmp_path), "--no-output"]) == 0


def test_old_scheme_reported_as_info(cli, tmp_path, capsys):
    """旧形式は参考情報にとどめ、異常にしない（既存データ対応）。"""
    _img(tmp_path / "A店" / "顔写真.jpg")

    code = cli.main([str(tmp_path), "--no-output"])
    assert code == 0
    assert "参考 1 件" in capsys.readouterr().out


def test_missing_folder_exits_two(cli, tmp_path, capsys):
    assert cli.main([str(tmp_path / "無い"), "--no-output"]) == 2
