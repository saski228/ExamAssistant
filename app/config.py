from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "ExamAssistant API"
    debug: bool = False

    database_url: str = "sqlite:///./examassistant.db"

    jwt_secret: str = "CHANGE_ME"
    jwt_algorithm: str = "HS256"
    token_expire_days: int = 30

    free_gpt_url: str = "http://127.0.0.1:5500"

    # free_gpt | groq | openai | odirouter | stub
    ai_provider: str = "odirouter"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"

    # OdiRouter (Grok 4.5 free и др.)
    odirouter_api_key: str = ""
    odirouter_model: str = "free-grok-4.5"
    odirouter_base_url: str = "https://api.odirouter.ai/v1"

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_name: str = "ExamAssistant"

    admin_pin: str = "228337"
    admin_secret: str = "CHANGE_ADMIN_SECRET"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()