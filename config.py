import os
from pathlib import Path

basedir = Path(__file__).resolve().parent
INSTANCE_DIR = basedir / "instance"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-bank-pms-change-in-production"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or (
        f"sqlite:///{INSTANCE_DIR / 'bank_pms.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    WTF_CSRF_ENABLED = True
    UPLOAD_DIR = str(INSTANCE_DIR / "uploads")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    # Заготовка под локальный AI (Ollama, LM Studio и т.п.)
    AI_PROVIDER = os.environ.get("AI_PROVIDER", "stub")  # stub | ollama
    OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
