"""collect のテスト（実ファイル操作・日本語フォルダ名・PNG→JPG 変換）。

【ゲート】GUI なしで「リネーム済みの顔写真を <事業者名>.jpg に揃えて
まとめられ、元は壊さない」ことをここで保証する。
"""

from __future__ import annotations

import threading

from PIL import Image

from face_picker import collect, ledger
from face_picker.constants import COLLECT_DIRNAME


def _img(path, color=(200, 200, 200), size=(30, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


# ------------------------------------------------------------------
# 基本
# ------------------------------------------------------------------


def test_collect_copies_face_photo_as_business_name(tmp_path):
    """旧形式「顔写真.jpg」からもまとめられること（後方互換）。"""
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真.jpg")

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 1
    assert summary["failed"] == []
    dest = tmp_path / COLLECT_DIRNAME / "からあげ専門店コッコ.jpg"
    assert dest.exists()
    # 元ファイルは残る（コピーであって移動ではない）
    assert (folder / "顔写真.jpg").exists()


def test_collect_finds_new_scheme_source(tmp_path):
    """現行形式「顔写真_<元の名前>.jpg」を入力として見つけられること。

    ここが動かないとまとめが空振りする。
    """
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真_からあげ専門店コッコ_02.jpg")

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 1
    # まとめ先の名前は事業者名のまま（差し込み印刷の参照名を変えない）
    dest = tmp_path / COLLECT_DIRNAME / "からあげ専門店コッコ.jpg"
    assert dest.exists()


def test_collect_writes_ledger(tmp_path):
    """まとめ先は事業者名だが、元の名前は台帳から追える。"""
    folder = tmp_path / "からあげ専門店コッコ"
    _img(folder / "顔写真_からあげ専門店コッコ_02.jpg")

    summary = collect.collect_face_photos(tmp_path)
    assert summary["logged"] == 1

    row = ledger.read_rows(tmp_path)[0]
    assert row["event"] == "collect"
    assert row["folder_name"] == "からあげ専門店コッコ"
    assert row["source_name"] == "顔写真_からあげ専門店コッコ_02.jpg"
    assert row["original_name"] == "からあげ専門店コッコ_02"
    assert row["collect_name"] == "からあげ専門店コッコ.jpg"
    assert row["result"] == "ok"


def test_collect_ledger_records_skipped(tmp_path):
    """顔写真が無いフォルダも台帳に残る（まとめ漏れの検出用）。"""
    (tmp_path / "顔写真なし店").mkdir()

    collect.collect_face_photos(tmp_path)

    row = ledger.read_rows(tmp_path)[0]
    assert row["result"] == "skipped"
    assert row["folder_name"] == "顔写真なし店"


def test_collect_ledger_failure_does_not_fail_collect(tmp_path, monkeypatch):
    """台帳が書けなくてもまとめ自体は成功として扱う。"""

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ledger, "append_rows", boom)

    folder = tmp_path / "事業者"
    _img(folder / "顔写真_写真.jpg")
    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 1
    assert (tmp_path / COLLECT_DIRNAME / "事業者.jpg").exists()
    assert any("台帳の記録に失敗" in e for _, e in summary["failed"])


def test_collect_converts_png_to_jpg(tmp_path):
    folder = tmp_path / "けんちん汁の会"
    _img(folder / "顔写真.png")

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 1
    dest = tmp_path / COLLECT_DIRNAME / "けんちん汁の会.jpg"
    assert dest.exists()
    # 中身が本当に JPEG になっていること
    with Image.open(dest) as img:
        assert img.format == "JPEG"
    # 元の PNG は残る
    assert (folder / "顔写真.png").exists()


def test_collect_converts_transparent_png(tmp_path):
    """透過 PNG（RGBA）でも JPEG に変換できること。"""
    folder = tmp_path / "事業者"
    folder.mkdir()
    Image.new("RGBA", (30, 40), (10, 20, 30, 128)).save(folder / "顔写真.png")

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 1
    dest = tmp_path / COLLECT_DIRNAME / "事業者.jpg"
    with Image.open(dest) as img:
        assert img.format == "JPEG"
        assert img.mode == "RGB"


def test_collect_skips_folder_without_face_photo(tmp_path):
    folder = tmp_path / "事業者"
    _img(folder / "料理.jpg")  # 顔写真.* は無い

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 0
    assert summary["skipped"] == 1
    assert not (tmp_path / COLLECT_DIRNAME).exists()


def test_collect_multiple_folders(tmp_path):
    for name in ["事業者A", "事業者B", "事業者C"]:
        _img(tmp_path / name / "顔写真.jpg")

    summary = collect.collect_face_photos(tmp_path)

    assert summary["collected"] == 3
    for name in ["事業者A", "事業者B", "事業者C"]:
        assert (tmp_path / COLLECT_DIRNAME / f"{name}.jpg").exists()
    assert sorted(summary["collected_names"]) == ["事業者A", "事業者B", "事業者C"]


def test_collect_ignores_collect_dir_itself(tmp_path):
    """まとめ先フォルダを事業者フォルダとして拾わないこと（再実行しても安全）。"""
    _img(tmp_path / "事業者A" / "顔写真.jpg")
    collect.collect_face_photos(tmp_path)
    # 1 回目で 差込用顔写真/ ができる。2 回目でそれを走査対象にしない。
    summary = collect.collect_face_photos(tmp_path)
    assert summary["collected"] == 1  # 事業者A のみ、差込用顔写真 は数えない


def test_collect_overwrites_on_rerun(tmp_path):
    """選び直して再実行すると、まとめ先が最新の 1 枚に更新されること。"""
    folder = tmp_path / "事業者"
    _img(folder / "顔写真.jpg", color=(255, 0, 0), size=(30, 40))
    collect.collect_face_photos(tmp_path)

    # 顔写真を差し替えて再実行
    _img(folder / "顔写真.jpg", color=(0, 0, 255), size=(60, 80))
    collect.collect_face_photos(tmp_path)

    dest = tmp_path / COLLECT_DIRNAME / "事業者.jpg"
    with Image.open(dest) as img:
        assert img.size == (60, 80)  # 新しい方に更新されている


def test_collect_jpeg_copied_without_reencode(tmp_path):
    """JPEG はバイト列ごとコピーされ、再エンコードされないこと。"""
    folder = tmp_path / "事業者"
    src = _img(folder / "顔写真.jpg")

    collect.collect_face_photos(tmp_path)

    dest = tmp_path / COLLECT_DIRNAME / "事業者.jpg"
    assert dest.read_bytes() == src.read_bytes()


def test_collect_cancel_keeps_done(tmp_path):
    for i in range(4):
        _img(tmp_path / f"事業者{i}" / "顔写真.jpg")

    cancel = threading.Event()

    def cb(current, total, msg):
        if current >= 2:
            cancel.set()

    summary = collect.collect_face_photos(
        tmp_path, progress_cb=cb, cancel_event=cancel
    )
    assert summary["cancelled"] is True
    assert 0 < summary["collected"] < 4


def test_collect_empty_base(tmp_path):
    summary = collect.collect_face_photos(tmp_path)
    assert summary["collected"] == 0
    assert summary["skipped"] == 0
    assert summary["total"] == 0


def test_collect_explicit_folders(tmp_path):
    """folders を明示指定した場合はそのフォルダだけを対象にすること。"""
    _img(tmp_path / "事業者A" / "顔写真.jpg")
    _img(tmp_path / "事業者B" / "顔写真.jpg")

    summary = collect.collect_face_photos(tmp_path, folders=[tmp_path / "事業者A"])

    assert summary["collected"] == 1
    assert (tmp_path / COLLECT_DIRNAME / "事業者A.jpg").exists()
    assert not (tmp_path / COLLECT_DIRNAME / "事業者B.jpg").exists()
