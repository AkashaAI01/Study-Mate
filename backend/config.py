from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Study Mate"
    agent_name: str = "AK"
    app_version: str = "1.0.0"
    debug: bool = False

    # Secrets and private values. They come from .env only, never from code.
    groq_api_key: SecretStr = SecretStr("")
    drive_api_key: SecretStr = SecretStr("")
    drive_folder_id: str = ""
    # Google Drive study materials (service account). The JSON key file must live
    # OUTSIDE the repository; only its path is configured here.
    google_service_account_file: str = ""
    drive_handouts_folder_id: str = ""
    drive_midterm_folder_id: str = ""
    drive_final_term_folder_id: str = ""
    drive_assignments_folder_id: str = ""
    owner_number: str = ""
    bot_number: str = ""
    adapter_shared_secret: SecretStr = SecretStr("")
    master_owner_id: str = ""
    adapter_port: int = 3001
    adapter_allow: str = "send_text,send_document"
    # Read by the Node adapter only; declared here so the shared .env is accepted.
    adapter_debug: str = ""
    adapter_log_level: str = ""
    database_url: str = "sqlite:///storage/study_mate.db"
    # DELETE works on Azure Files (network storage). WAL is faster but only for a local disk.
    sqlite_journal_mode: str = "DELETE"
    # Study materials (Day 4)
    uploads_dir: str = "storage/uploads"
    chroma_path: str = "storage/chroma"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    max_pdf_mb: int = 20  # the biggest PDF AK reads, to answer questions from it
    max_send_mb: int = 60  # the biggest file of any format AK downloads from Drive and sends
    max_pdf_pages: int = 300
    # Questions and answers (Day 5)
    groq_model: str = "openai/gpt-oss-20b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: int = 25
    ask_min_score: float = 0.30
    ask_top_k: int = 4
    # Runs the daily group timer. Tests switch it off.
    scheduler_enabled: bool = True
    # Old settings, no longer used. Kept only so an older .env file still loads.
    chat_history_messages: int = 10
    chat_history_ttl_seconds: int = 1800
    # AK AI conversation. AK talks ONLY to the Master Owner and WhatsApp group admins.
    chat_max_tokens: int = 600
    owner_call_name: str = "Akasha Boss"  # how AK addresses the Master Owner
    owner_aliases: str = "akasha"  # comma-separated names that mean the owner (roast guard)
    ai_private_allow: str = ""  # extra numbers allowed to chat privately (default: nobody)
    chat_context_messages: int = 30  # how many recent group messages the AI may see
    chat_context_max_chars: int = 6000
    chat_retention_days: int = 7  # stored group messages are deleted after this
    chat_max_stored_per_chat: int = 200  # ...and only this many are kept per chat
    # Images, stickers and voice notes (vision needs a model that accepts images)
    groq_vision_model: str = ""  # empty = off. Choose one with scripts/check_ai_models.py
    groq_stt_model: str = "whisper-large-v3-turbo"
    stt_language: str = ""  # empty = detect automatically; "ur" forces Urdu
    max_image_mb: int = 5
    max_audio_mb: int = 20
    max_audio_seconds: int = 300

    # !solve gdb / !solve assignment. The defaults fit Groq's free limit of 8K tokens a
    # minute for this model; raise them if your plan allows more.
    solve_model: str = "openai/gpt-oss-120b"
    solve_max_tokens: int = 4500  # most tokens for one answer part
    solve_tokens_per_minute: int = 8000
    solve_timeout_seconds: int = 180

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()