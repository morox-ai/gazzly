from gazzly.settings import DatabaseSettings


def test_database_url_keeps_special_characters_in_password() -> None:
    settings = DatabaseSettings.model_validate({"password": "ab/cd@ef#1:%"})
    assert settings.url.password == "ab/cd@ef#1:%"
    assert settings.url.host == "127.0.0.1"
