from preferences import get_preferences, initialize_preferences, set_preference


def test_preferences_persist_between_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_STATE_PATH", str(tmp_path / "bot_state.db"))
    initialize_preferences()
    assert get_preferences(123456) == {"quality": "best", "format": "video"}

    set_preference(123456, "quality", "720")
    set_preference(123456, "format", "audio")

    assert get_preferences(123456) == {"quality": "720", "format": "audio"}
