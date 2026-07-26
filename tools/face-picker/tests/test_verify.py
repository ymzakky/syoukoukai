"""verify のテスト（振り分けの誤り検出）。

【ゲート】元のファイル名を残す目的そのもの。ここが動かないなら、
名前を残している意味がない。
"""

from __future__ import annotations

from PIL import Image

from face_picker import verify


def _img(path, size=(20, 20)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 200, 200)).save(path)
    return path


# ------------------------------------------------------------------
# 店舗名の抽出（store-sorter と同じ規則）
# ------------------------------------------------------------------


def test_extract_store_name():
    assert verify.extract_store_name("からあげ専門店コッコ_02.jpg") == "からあげ専門店コッコ"
    assert verify.extract_store_name("店名だけ.jpg") == "店名だけ"
    assert verify.extract_store_name("店_a_b.jpg") == "店"


# ------------------------------------------------------------------
# 1 フォルダの検査
# ------------------------------------------------------------------


def test_consistent_folder_has_no_warning(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真_からあげ専門店コッコ_02.jpg")
    assert verify.check_folder_consistency(folder) is None


def test_detects_photo_from_another_store(tmp_path):
    """別の店の写真が入っていたら警告すること（主目的）。"""
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真_たこ焼き山田_01.jpg")

    message = verify.check_folder_consistency(folder)
    assert message is not None
    assert "たこ焼き山田_01" in message


def test_normalizes_before_comparing(tmp_path):
    """全角・半角・空白の違いは食い違いとしない。"""
    folder = tmp_path / "ＡＢＣ商店"
    _img(folder / "顔写真_ABC商店_01.jpg")
    assert verify.check_folder_consistency(folder) is None


def test_old_scheme_is_not_flagged(tmp_path):
    """旧形式は元の名前が分からないので、判定せず警告もしない。

    既存データが大量に警告を出して、本物の食い違いが埋もれるのを防ぐ。
    """
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真.jpg")
    assert verify.check_folder_consistency(folder) is None


def test_unprocessed_folder_is_not_flagged(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "まだの写真.jpg")
    assert verify.check_folder_consistency(folder) is None


def test_name_without_underscore_is_not_flagged(tmp_path):
    """「_」が無い名前は店舗名を切り出せないので判定しない。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔写真_事業者.jpg")
    assert verify.check_folder_consistency(folder) is None


# ------------------------------------------------------------------
# 全体走査
# ------------------------------------------------------------------


def test_scan_mismatches_finds_only_bad_folders(tmp_path):
    ok = tmp_path / "けんちん汁の会"
    _img(ok / "顔写真_けんちん汁の会_02.jpg")

    bad = tmp_path / "からあげ専門店コッコ"
    _img(bad / "顔写真_たこ焼き山田_01.jpg")

    found = verify.scan_mismatches(tmp_path)

    assert len(found) == 1
    assert found[0].folder_name == "からあげ専門店コッコ"
    assert found[0].extracted_name == "たこ焼き山田"
    assert found[0].original_stem == "たこ焼き山田_01"


def test_scan_mismatches_empty_when_clean(tmp_path):
    for name in ["A店", "B店"]:
        _img(tmp_path / name / f"顔写真_{name}_01.jpg")
    assert verify.scan_mismatches(tmp_path) == []


def test_scan_works_without_ledger(tmp_path):
    """台帳が無くても検出できること（ファイル名に残している価値）。"""
    bad = tmp_path / "A店"
    _img(bad / "顔写真_B店_01.jpg")

    from face_picker import ledger

    assert not ledger.ledger_path(tmp_path).exists()
    assert len(verify.scan_mismatches(tmp_path)) == 1
