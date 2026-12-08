from enterprise_assistant.settings import Settings

def test_dotenv_precedes_injected_environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "injected-fixture")
    monkeypatch.setenv("OPENROUTER_MODEL", "injected-model")
    (tmp_path / ".env").write_text("OPENROUTER_API_KEY=local-fixture\nOPENROUTER_MODEL=local-model\n", encoding="utf-8")
    settings = Settings()
    assert settings.openrouter_api_key.get_secret_value() == "local-fixture"
    assert settings.openrouter_model == "local-model"

def test_missing_dotenv_value_can_use_environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_MODEL", "deployment-model")
    assert Settings().openrouter_model == "deployment-model"
