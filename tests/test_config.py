import config


def test_llm_defaults_to_current_deepseek_model():
    assert config.LLM_MODEL == "deepseek-flash"
    assert config.LLM_BASE_URL == "https://api.deepseek.com"


def test_transcripts_are_not_stored_by_default():
    assert config.STORE_TRANSCRIPTS is False


def test_flag_parsing(monkeypatch):
    monkeypatch.setenv("SOME_FLAG", "Yes")
    assert config._flag("SOME_FLAG") is True
    monkeypatch.setenv("SOME_FLAG", "0")
    assert config._flag("SOME_FLAG") is False
    monkeypatch.delenv("SOME_FLAG")
    assert config._flag("SOME_FLAG", default=True) is True
