from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    google_api_key: str
    llm_model: str = "gemini-3.5-flash-lite"
    chunk_size: int = 1000
    chunk_overlap: int = 200
    retriever_k: int = 6
    jwt_secret: str
    database_url: str
    users_db_path: str = "users.db"
    email_mode: str = "outbox"
    ops_email: str = "ops@kestrel.example"
    email_from: str = "assistant@kestrel.example"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    max_issues_per_hour: int = 10
    chat_limit_per_minute: int = 5
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
