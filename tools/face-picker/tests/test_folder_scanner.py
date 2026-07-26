"""folder_scanner のテスト。"""

from __future__ import annotations

from PIL import Image

from face_picker import folder_scanner


def _img(path, size=(20, 20)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 200, 200)).save(path)
    return path


def test_list_business_folders_sorted(tmp_path):
    for name in ["けんちん汁の会", "からあげ専門店コッコ", "とうもろこし天ぷら"]:
        (tmp_path / name).mkdir()
    names = [p.name for p in folder_scanner.list_business_folders(tmp_path)]
    assert names == sorted(names)
    assert len(names) == 3


def test_list_business_folders_excludes_special(tmp_path):
    """`_` や `.` で始まるフォルダ、ファイルは除外されること。"""
    (tmp_path / "事業者A").mkdir()
    (tmp_path / "_作業用").mkdir()
    (tmp_path / ".hidden").mkdir()
    _img(tmp_path / "ファイル.jpg")
    names = [p.name for p in folder_scanner.list_business_folders(tmp_path)]
    assert names == ["事業者A"]


def test_list_business_folders_missing_dir(tmp_path):
    assert folder_scanner.list_business_folders(tmp_path / "無い") == []


def test_list_business_folders_excludes_collect_dir(tmp_path):
    """まとめ先「差込用顔写真」は事業者フォルダとして拾わないこと。"""
    from face_picker.constants import COLLECT_DIRNAME

    (tmp_path / "事業者A").mkdir()
    (tmp_path / COLLECT_DIRNAME).mkdir()
    names = [p.name for p in folder_scanner.list_business_folders(tmp_path)]
    assert names == ["事業者A"]


def test_list_images_filters_and_sorts(tmp_path):
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "b_02.jpg")
    _img(folder / "a_01.png")
    (folder / "メモ.txt").write_text("not an image", encoding="utf-8")
    names = [p.name for p in folder_scanner.list_images(folder)]
    assert names == ["a_01.png", "b_02.jpg"]


def test_list_images_uppercase_extension(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "写真.JPG")
    assert len(folder_scanner.list_images(folder)) == 1


def test_existing_target_found(tmp_path):
    """旧形式「顔写真.jpg」も処理済みとして検出する（既存データの後方互換）。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    _img(folder / "その他.jpg")
    found = folder_scanner.existing_target(folder)
    assert found is not None and found.name == "顔写真.jpg"


def test_existing_target_png(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.png")
    assert folder_scanner.existing_target(folder) is not None


def test_existing_target_absent(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "普通の写真.jpg")
    assert folder_scanner.existing_target(folder) is None


def test_existing_target_partial_name_not_matched(tmp_path):
    """「顔写真候補.jpg」は対象外。

    区切りを「_」にしたのは、前方一致にしてもこの種のファイルを
    誤検出しないため。ここが崩れると無関係な写真を処理済みと誤認する。
    """
    folder = tmp_path / "事業者"
    _img(folder / "顔写真候補.jpg")
    assert folder_scanner.existing_target(folder) is None


# ------------------------------------------------------------------
# 元の名前を残した現行形式（顔写真_<元の名前>.jpg）
# ------------------------------------------------------------------


def test_existing_target_finds_new_scheme(tmp_path):
    """現行形式「顔写真_<元の名前>.jpg」を処理済みとして検出する。

    ここが動かないと、再解析で全フォルダが未処理に見え、
    差込用まとめも入力を見つけられなくなる。
    """
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真_からあげ専門店コッコ_02.jpg")
    _img(folder / "からあげ専門店コッコ_01.jpg")
    found = folder_scanner.existing_target(folder)
    assert found is not None
    assert found.name == "顔写真_からあげ専門店コッコ_02.jpg"


def test_existing_target_prefers_new_over_old(tmp_path):
    """新旧が混在する場合は、元の名前を持つ現行形式を優先する。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg")
    _img(folder / "顔写真_元の名前_01.jpg")
    found = folder_scanner.existing_target(folder)
    assert found is not None and found.name == "顔写真_元の名前_01.jpg"


def test_is_target_name_accepts_both_schemes():
    from pathlib import Path

    assert folder_scanner.is_target_name(Path("顔写真.jpg"))
    assert folder_scanner.is_target_name(Path("顔写真_元の名前_01.png"))
    assert not folder_scanner.is_target_name(Path("顔写真候補.jpg"))
    assert not folder_scanner.is_target_name(Path("普通の写真.jpg"))


def test_original_stem_from_target():
    """埋め込まれた元の名前を取り出せる（旧形式は不明＝空文字）。"""
    from pathlib import Path

    assert (
        folder_scanner.original_stem_from_target(Path("顔写真_からあげ_02.jpg"))
        == "からあげ_02"
    )
    assert folder_scanner.original_stem_from_target(Path("顔写真.jpg")) == ""
    assert folder_scanner.original_stem_from_target(Path("無関係.jpg")) == ""
