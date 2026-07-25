"""cascade_loader のテスト（OpenCV 5 でカスケードが消えた場合の経路を含む）。"""

from __future__ import annotations

import pytest

from face_picker import cascade_loader as cl


def _clear_cache():
    cl.load_cascade.cache_clear()


@pytest.fixture(autouse=True)
def _isolate_cache():
    """lru_cache が他テストへ影響しないよう毎回クリアする。"""
    _clear_cache()
    yield
    _clear_cache()


# ------------------------------------------------------------------
# 正常系（opencv-python 4 系が入っている前提）
# ------------------------------------------------------------------


def test_find_required_cascades():
    """本ツールが依存する 4 つのカスケードが解決できること。"""
    pytest.importorskip("cv2")
    for name in (
        cl.CASCADE_FRONTAL_DEFAULT,
        cl.CASCADE_FRONTAL_ALT2,
        cl.CASCADE_PROFILE,
        cl.CASCADE_EYE,
    ):
        assert cl.find_cascade_file(name) is not None, f"{name} が見つからない"


def test_load_cascade_not_empty():
    pytest.importorskip("cv2")
    cascade = cl.load_cascade(cl.CASCADE_FRONTAL_DEFAULT)
    assert not cascade.empty()


def test_preflight_check_passes():
    pytest.importorskip("cv2")
    assert cl.preflight_check() is None


def test_load_cascade_from_japanese_path(tmp_path):
    """日本語を含むパスに置かれた XML でも読み込めること。

    cv2.CascadeClassifier(path) は非 ASCII パスだと例外を出さずに
    empty() == True を返す。本リポジトリ自体が C:\\dev\\商工会議所\\ 配下に
    あるため、この退行は「顔検出が全く動かない」形で表面化する。
    """
    pytest.importorskip("cv2")
    import shutil

    src = cl.find_cascade_file(cl.CASCADE_FRONTAL_DEFAULT)
    assert src is not None

    jp_dir = tmp_path / "商工会議所" / "事業者データ"
    jp_dir.mkdir(parents=True)
    dst = jp_dir / cl.CASCADE_FRONTAL_DEFAULT
    shutil.copyfile(src, dst)

    cascade = cl._read_cascade(dst)
    assert cascade is not None, "日本語パスのカスケードを読み込めていない"
    assert not cascade.empty()


# ------------------------------------------------------------------
# 異常系（OpenCV 5 相当 = カスケードが存在しない）
# ------------------------------------------------------------------


def test_missing_cascade_raises_with_japanese_guidance(monkeypatch):
    """カスケードが無い場合、再インストール手順を含む日本語例外を送出すること。"""
    pytest.importorskip("cv2")
    monkeypatch.setattr(cl, "find_cascade_file", lambda _name: None)
    _clear_cache()

    with pytest.raises(cl.CascadeUnavailableError) as excinfo:
        cl.load_cascade(cl.CASCADE_FRONTAL_DEFAULT)

    msg = str(excinfo.value)
    assert "顔検出" in msg
    assert "opencv-python" in msg
    assert ">=4.8,<5" in msg


def test_preflight_check_reports_missing_cascade(monkeypatch):
    pytest.importorskip("cv2")
    monkeypatch.setattr(cl, "find_cascade_file", lambda _name: None)
    _clear_cache()

    msg = cl.preflight_check()
    assert msg is not None
    assert "opencv-python" in msg


def test_load_optional_cascade_returns_none_on_missing(monkeypatch):
    """任意カスケード（目・横顔）は欠落しても例外にしない。"""
    monkeypatch.setattr(cl, "find_cascade_file", lambda _name: None)
    _clear_cache()
    assert cl.load_optional_cascade(cl.CASCADE_EYE) is None
