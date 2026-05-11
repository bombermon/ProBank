from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class AIAgentMeta:
    provider: str
    model: Optional[str]
    available: bool
    message: str


class BaseLocalAIAgent(ABC):
    """Контракт для локального AI-ассистента (Ollama, LM Studio, vLLM и т.д.)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        pass

    @abstractmethod
    def meta(self) -> AIAgentMeta:
        pass

    @abstractmethod
    def suggest_subtasks(self, project_context: str, task_title: str) -> str:
        """Вернуть текст с предложением декомпозиции или подсказками."""

    @abstractmethod
    def summarize_project(self, name: str, description: str, tasks: List[Dict[str, Any]]) -> str:
        pass

    @abstractmethod
    def run_markdown_task(self, task_name: str, prompt: str) -> str:
        """Выполнить произвольный markdown-сценарий внутри локального AI-контура."""

    @abstractmethod
    def propose_subtasks_structured(
        self,
        project_context: str,
        parent_title: str,
        parent_description: str,
        team_users: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Вернуть словарь: {"items": [{title, description, priority, assignee_id}], "note": str|None}.
        priority: low|medium|high|critical; assignee_id — id из team_users или null.
        """
        ...

    @abstractmethod
    def propose_gantt_schedule(
        self,
        project_context: str,
        tasks_snapshot: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Предложить даты для Ганта: {"items": [{task_key, start, end}], "note": str|None}.
        start/end — YYYY-MM-DD, end включительный последний день работ.
        """
        ...
