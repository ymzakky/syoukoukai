"""master_check のテスト（CSV 読み込み・文字コード・突き合わせ）。

【ゲート】GUI なしで「マスタと突き合わせ、顔写真が不足している事業者を
正しく洗い出せる」ことをここで保証する。
"""

from __future__ import annotations

from pathlib import Path

from face_picker import master_check
from face_picker.models import FolderResult, FolderStatus


def _write_csv(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding)
    return path


def _result(name, status=FolderStatus.AUTO, chosen=True):
    folder = Path("/base") / name
    return FolderResult(
        folder=folder,
        status=status,
        chosen=(folder / "顔写真.jpg") if chosen else None,
    )


# ------------------------------------------------------------------
# 正規化
# ------------------------------------------------------------------


def test_normalize_unifies_width_and_spaces():
    assert master_check.normalize("ＡＢＣ　店") == master_check.normalize("abc店")
    assert master_check.normalize(" 事 業 者 ") == "事業者"


def test_normalize_none():
    assert master_check.normalize(None) == ""


# ------------------------------------------------------------------
# CSV 読み込み
# ------------------------------------------------------------------


def test_read_rows_utf8(tmp_path):
    csv = _write_csv(tmp_path / "m.csv", "事業者名,担当\nからあげコッコ,山田\n")
    rows = master_check.read_rows(csv)
    assert rows[0] == ["事業者名", "担当"]
    assert rows[1] == ["からあげコッコ", "山田"]


def test_read_rows_cp932(tmp_path):
    """Excel 由来の Shift-JIS(cp932) でも読めること。"""
    csv = _write_csv(
        tmp_path / "m.csv", "事業者名,担当\nけんちん汁の会,鈴木\n", encoding="cp932"
    )
    rows = master_check.read_rows(csv)
    assert rows[1][0] == "けんちん汁の会"


def test_read_rows_utf8_bom(tmp_path):
    csv = _write_csv(tmp_path / "m.csv", "事業者名\nコッコ\n", encoding="utf-8-sig")
    rows = master_check.read_rows(csv)
    # BOM がヘッダーに混ざらないこと
    assert rows[0] == ["事業者名"]


def test_headers(tmp_path):
    csv = _write_csv(tmp_path / "m.csv", "番号,事業者名,住所\n1,コッコ,東京\n")
    assert master_check.headers(csv) == ["番号", "事業者名", "住所"]


def test_guess_name_column():
    assert master_check.guess_name_column(["番号", "事業者名", "住所"]) == 1
    assert master_check.guess_name_column(["ID", "店舗名"]) == 1
    # 見つからなければ先頭
    assert master_check.guess_name_column(["列1", "列2"]) == 0


# ------------------------------------------------------------------
# マスタ名の抽出
# ------------------------------------------------------------------


def test_read_master_names_basic(tmp_path):
    csv = _write_csv(
        tmp_path / "m.csv",
        "事業者名\nからあげコッコ\nけんちん汁の会\nとうもろこし天ぷら\n",
    )
    names = master_check.read_master_names(csv, 0)
    assert names == ["からあげコッコ", "けんちん汁の会", "とうもろこし天ぷら"]


def test_read_master_names_dedup_and_skip_empty(tmp_path):
    csv = _write_csv(
        tmp_path / "m.csv", "事業者名\nコッコ\n\nコッコ\n　\nけんちん\n"
    )
    names = master_check.read_master_names(csv, 0)
    assert names == ["コッコ", "けんちん"]


def test_read_master_names_no_header(tmp_path):
    csv = _write_csv(tmp_path / "m.csv", "コッコ\nけんちん\n")
    names = master_check.read_master_names(csv, 0, has_header=False)
    assert names == ["コッコ", "けんちん"]


def test_read_master_names_column_index(tmp_path):
    csv = _write_csv(tmp_path / "m.csv", "番号,事業者名\n1,コッコ\n2,けんちん\n")
    assert master_check.read_master_names(csv, 1) == ["コッコ", "けんちん"]


# ------------------------------------------------------------------
# 突き合わせ
# ------------------------------------------------------------------


def test_compare_marks_present_and_missing():
    results = [
        _result("コッコ", FolderStatus.AUTO, chosen=True),  # 顔写真あり
        _result("けんちん", FolderStatus.UNRESOLVED, chosen=False),  # 不足
    ]
    comp = master_check.compare(["コッコ", "けんちん"], results)

    assert comp.total == 2
    assert comp.with_photo == ["コッコ"]
    assert comp.missing_with_folder == ["けんちん"]
    assert comp.missing_no_folder == []

    assert results[0].in_master is True and results[0].master_missing is False
    assert results[1].in_master is True and results[1].master_missing is True


def test_compare_missing_no_folder():
    """マスタにあるがフォルダが無い事業者を拾うこと。"""
    results = [_result("コッコ", FolderStatus.AUTO, chosen=True)]
    comp = master_check.compare(["コッコ", "存在しない店"], results)
    assert comp.missing_no_folder == ["存在しない店"]
    assert comp.missing_count == 1


def test_compare_extra_folder_not_in_master():
    results = [
        _result("コッコ", FolderStatus.AUTO, chosen=True),
        _result("マスタ外の店", FolderStatus.AUTO, chosen=True),
    ]
    comp = master_check.compare(["コッコ"], results)
    assert comp.extra_folders == ["マスタ外の店"]
    assert results[1].in_master is False
    assert results[1].master_missing is False


def test_compare_normalizes_names():
    """全角/半角・空白のゆらぎを吸収して一致させること。"""
    results = [_result("ＡＢＣ 商店", FolderStatus.AUTO, chosen=True)]
    comp = master_check.compare(["abc商店"], results)
    assert comp.with_photo == ["abc商店"]
    assert results[0].master_missing is False


def test_compare_done_folder_counts_as_present():
    """処理済み（DONE）フォルダは顔写真ありとみなすこと。"""
    results = [_result("コッコ", FolderStatus.DONE, chosen=True)]
    comp = master_check.compare(["コッコ"], results)
    assert comp.with_photo == ["コッコ"]


def test_compare_empty_folder_counts_as_missing():
    results = [_result("コッコ", FolderStatus.EMPTY, chosen=False)]
    comp = master_check.compare(["コッコ"], results)
    assert comp.missing_with_folder == ["コッコ"]
    assert results[0].master_missing is True


def test_compare_recompute_resets_flags():
    """再照合で、前回付けたフラグが持ち越されないこと。"""
    r = _result("コッコ", FolderStatus.UNRESOLVED, chosen=False)
    master_check.compare(["コッコ"], [r])
    assert r.master_missing is True
    # 顔写真を選び直した想定でステータスを更新して再照合
    r.status = FolderStatus.AUTO
    r.chosen = r.folder / "顔写真.jpg"
    master_check.compare(["コッコ"], [r])
    assert r.master_missing is False


def test_clear_removes_flags():
    r = _result("コッコ", FolderStatus.UNRESOLVED, chosen=False)
    master_check.compare(["コッコ"], [r])
    master_check.clear([r])
    assert r.in_master is None
    assert r.master_missing is False
