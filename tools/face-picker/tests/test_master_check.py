"""master_check のテスト（Excel/CSV 読み込み・突き合わせ）。

【ゲート】GUI なしで「マスタと突き合わせ、顔写真が不足している事業者を
正しく洗い出せる」ことをここで保証する。マスタは Excel が既定で、CSV は
過去に書き出したファイル向けの後方互換として読めることを確認する。
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from openpyxl import Workbook

from face_picker import master_check
from face_picker.models import FolderResult, FolderStatus


def _write_xlsx(
    path: Path, rows: Sequence[Sequence[object]], sheet: Optional[str] = None
) -> Path:
    """行の並びから .xlsx を作る。``sheet`` を渡すとシート名を付ける。"""
    workbook = Workbook()
    worksheet = workbook.active
    if sheet:
        worksheet.title = sheet
    for row in rows:
        worksheet.append(list(row))
    workbook.save(path)
    return path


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
# Excel 読み込み
# ------------------------------------------------------------------


def test_read_rows_xlsx(tmp_path):
    book = _write_xlsx(
        tmp_path / "m.xlsx", [["事業者名", "担当"], ["からあげコッコ", "山田"]]
    )
    rows = master_check.read_rows(book)
    assert rows[0] == ["事業者名", "担当"]
    assert rows[1] == ["からあげコッコ", "山田"]


def test_read_rows_xlsx_numbers_are_not_floats(tmp_path):
    """整数のセルが 1.0 のような表記にならないこと。"""
    book = _write_xlsx(tmp_path / "m.xlsx", [["番号", "事業者名"], [1, "コッコ"]])
    rows = master_check.read_rows(book)
    assert rows[1] == ["1", "コッコ"]


def test_read_rows_xlsx_empty_cells_become_blank(tmp_path):
    """空セルは空文字になり、行の途中の空欄で列がずれないこと。"""
    book = _write_xlsx(
        tmp_path / "m.xlsx", [["番号", "事業者名", "住所"], [1, None, "東京"]]
    )
    rows = master_check.read_rows(book)
    assert rows[1] == ["1", "", "東京"]


def test_read_rows_xlsx_drops_trailing_blank_rows(tmp_path):
    """末尾の空行を落とすこと（Excel は書式だけの行を持ち回ることがある）。"""
    book = _write_xlsx(
        tmp_path / "m.xlsx",
        [["事業者名"], ["コッコ"], [None], [None]],
    )
    rows = master_check.read_rows(book)
    assert rows == [["事業者名"], ["コッコ"]]


def test_read_rows_xlsx_uses_active_sheet_by_default(tmp_path):
    book = _write_xlsx(tmp_path / "m.xlsx", [["事業者名"], ["コッコ"]], sheet="出店者")
    assert master_check.read_rows(book)[1] == ["コッコ"]


def test_read_rows_xlsx_named_sheet(tmp_path):
    """シート名を指定して、そのシートを読めること。"""
    workbook = Workbook()
    first = workbook.active
    first.title = "説明"
    first.append(["このシートは説明用"])
    second = workbook.create_sheet("出店者一覧")
    second.append(["事業者名"])
    second.append(["けんちん汁の会"])
    path = tmp_path / "m.xlsx"
    workbook.save(path)

    rows = master_check.read_rows(path, sheet="出店者一覧")
    assert rows[1] == ["けんちん汁の会"]
    # シート名を省略したらアクティブシート（＝1 枚目）を読む
    assert master_check.read_rows(path)[0] == ["このシートは説明用"]


def test_read_rows_xlsx_unknown_sheet(tmp_path):
    book = _write_xlsx(tmp_path / "m.xlsx", [["事業者名"], ["コッコ"]])
    try:
        master_check.read_rows(book, sheet="無いシート")
    except ValueError as exc:
        assert "無いシート" in str(exc)
    else:  # pragma: no cover - 失敗時のみ
        raise AssertionError("存在しないシート名はエラーになること")


def test_sheet_names(tmp_path):
    workbook = Workbook()
    workbook.active.title = "説明"
    workbook.create_sheet("出店者一覧")
    path = tmp_path / "m.xlsx"
    workbook.save(path)
    assert master_check.sheet_names(path) == ["説明", "出店者一覧"]


def test_sheet_names_csv_is_empty(tmp_path):
    """CSV にはシートが無いので空リストを返すこと。"""
    csv = _write_csv(tmp_path / "m.csv", "事業者名\nコッコ\n")
    assert master_check.sheet_names(csv) == []


def test_headers_xlsx(tmp_path):
    book = _write_xlsx(
        tmp_path / "m.xlsx", [["番号", "事業者名", "住所"], [1, "コッコ", "東京"]]
    )
    assert master_check.headers(book) == ["番号", "事業者名", "住所"]


# ------------------------------------------------------------------
# CSV 読み込み（後方互換）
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


def test_read_master_names_xlsx(tmp_path):
    book = _write_xlsx(
        tmp_path / "m.xlsx",
        [
            ["番号", "事業者名"],
            [1, "からあげコッコ"],
            [2, "けんちん汁の会"],
            [3, "とうもろこし天ぷら"],
        ],
    )
    names = master_check.read_master_names(book, 1)
    assert names == ["からあげコッコ", "けんちん汁の会", "とうもろこし天ぷら"]


def test_read_master_names_xlsx_dedup_and_skip_empty(tmp_path):
    book = _write_xlsx(
        tmp_path / "m.xlsx",
        [["事業者名"], ["コッコ"], [None], ["コッコ"], ["　"], ["けんちん"]],
    )
    assert master_check.read_master_names(book, 0) == ["コッコ", "けんちん"]


def test_read_master_names_xlsx_named_sheet(tmp_path):
    workbook = Workbook()
    workbook.active.title = "説明"
    sheet = workbook.create_sheet("出店者一覧")
    sheet.append(["事業者名"])
    sheet.append(["コッコ"])
    path = tmp_path / "m.xlsx"
    workbook.save(path)

    assert master_check.read_master_names(path, 0, sheet="出店者一覧") == ["コッコ"]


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
