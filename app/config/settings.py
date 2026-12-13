from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str
    log_level: str = "INFO"
    log_file_path: str = "/logs/app.log"

settings = Settings()
