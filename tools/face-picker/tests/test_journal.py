"""journal のテスト。"""

from __future__ import annotations

from face_picker import journal


def _batch(batch_id="20260725-120000", n=1):
    return journal.JournalBatch(
        batch_id=batch_id,
        created_at="2026-07-25T12:00:00",
        base_dir="C:/base",
        entries=[
            journal.JournalEntry(
                folder=f"からあげ専門店コッコ{i}",
                original=f"からあげ専ゅ店コッコ_0{i}.jpg",
                renamed="顔写真.jpg",
            )
            for i in range(n)
        ],
    )


def test_round_trip(tmp_path):
    journal.append_batch(tmp_path, _batch(n=2))
    loaded = journal.load_batches(tmp_path)
    assert len(loaded) == 1
    assert loaded[0].batch_id == "20260725-120000"
    assert len(loaded[0].entries) == 2
    assert loaded[0].entries[0].folder == "からあげ専門店コッコ0"


def test_japanese_is_not_escaped(tmp_path):
    """履歴を人が読めるよう、日本語がそのまま保存されること。"""
    journal.append_batch(tmp_path, _batch())
    text = journal.journal_path(tmp_path).read_text(encoding="utf-8")
    assert "からあげ専門店コッコ" in text
    assert "\\u" not in text


def test_load_missing_file_returns_empty(tmp_path):
    assert journal.load_batches(tmp_path) == []


def test_load_broken_json_returns_empty(tmp_path):
    """壊れた履歴でも例外を投げず、ツールを使い続けられること。"""
    journal.journal_path(tmp_path).write_text("{壊れた", encoding="utf-8")
    assert journal.load_batches(tmp_path) == []


def test_load_non_list_json_returns_empty(tmp_path):
    journal.journal_path(tmp_path).write_text('{"a": 1}', encoding="utf-8")
    assert journal.load_batches(tmp_path) == []


def test_append_multiple_batches(tmp_path):
    journal.append_batch(tmp_path, _batch("A"))
    journal.append_batch(tmp_path, _batch("B"))
    assert [b.batch_id for b in journal.load_batches(tmp_path)] == ["A", "B"]


def test_latest_batch(tmp_path):
    assert journal.latest_batch(tmp_path) is None
    journal.append_batch(tmp_path, _batch("A"))
    journal.append_batch(tmp_path, _batch("B"))
    assert journal.latest_batch(tmp_path).batch_id == "B"


def test_remove_batch(tmp_path):
    journal.append_batch(tmp_path, _batch("A"))
    journal.append_batch(tmp_path, _batch("B"))
    journal.remove_batch(tmp_path, "A")
    assert [b.batch_id for b in journal.load_batches(tmp_path)] == ["B"]


def test_remove_nonexistent_batch_is_noop(tmp_path):
    journal.append_batch(tmp_path, _batch("A"))
    journal.remove_batch(tmp_path, "存在しない")
    assert len(journal.load_batches(tmp_path)) == 1


def test_no_temp_file_left_behind(tmp_path):
    journal.append_batch(tmp_path, _batch())
    leftovers = list(tmp_path.glob("*.tmp"))
    assert leftovers == []
