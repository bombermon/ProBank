from flask import current_app

from .ai_base import BaseLocalAIAgent
from .ai_ollama import OllamaLocalAIAgent
from .ai_stub import StubLocalAIAgent


def get_ai_agent() -> BaseLocalAIAgent:
    provider = (current_app.config.get("AI_PROVIDER") or "stub").lower()
    if provider == "ollama":
        return OllamaLocalAIAgent(
            base_url=current_app.config.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            model=current_app.config.get("OLLAMA_MODEL", "llama3.2"),
        )
    return StubLocalAIAgent()
