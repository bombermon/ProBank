from typing import Any, Dict, List

from .ai_base import AIAgentMeta, BaseLocalAIAgent


def _demo_structured_items() -> List[Dict[str, Any]]:
    return [
        {
            "title": "Согласовать критерии приёмки с комплаенсом",
            "description": "Зафиксировать чек-лист и ответственных.",
            "priority": "high",
            "assignee_id": None,
        },
        {
            "title": "Подготовить тест-план для контура",
            "description": "Описать сценарии и данные.",
            "priority": "medium",
            "assignee_id": None,
        },
    ]


class StubLocalAIAgent(BaseLocalAIAgent):
    @property
    def provider_name(self) -> str:
        return "stub"

    def meta(self) -> AIAgentMeta:
        return AIAgentMeta(
            provider="stub",
            model=None,
            available=False,
            message="Агент в режиме заглушки. Установите Ollama и задайте AI_PROVIDER=ollama в .env.",
        )

    def suggest_subtasks(self, project_context: str, task_title: str) -> str:
        return (
            "## Подсказка (без LLM)\n\n"
            "Локальная модель **не подключена**.\n\n"
            "### Как включить\n\n"
            "1. Установите **Ollama** (ollama.com) и загрузите модель.\n"
            "2. В `.env`: `AI_PROVIDER=ollama`, `OLLAMA_MODEL`, при необходимости `OLLAMA_BASE_URL`.\n"
            "3. Перезапустите приложение.\n\n"
            f"_Контекст:_ проект «{project_context[:80]}…», задача «{task_title}»."
        )

    def summarize_project(
        self, name: str, description: str, tasks: List[Dict[str, Any]]
    ) -> str:
        return (
            f"## Резюме (без LLM)\n\n"
            f"Проект **«{name}»**. В backlog **{len(tasks)}** записей.\n\n"
            "- Подключите **Ollama** для полноценного текста и markdown-разметки.\n"
        )

    def propose_subtasks_structured(
        self,
        project_context: str,
        parent_title: str,
        parent_description: str,
        team_users: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        items = _demo_structured_items()
        if team_users:
            try:
                dev = next(
                    (
                        u
                        for u in team_users
                        if str(u.get("role", "")).lower() == "developer"
                    ),
                    team_users[0],
                )
                wid = dev.get("id")
                if wid is not None:
                    items[1]["assignee_id"] = int(wid)
            except (TypeError, ValueError):
                pass
        return {
            "items": items,
            "note": (
                "Демо-предложения без LLM. Включите Ollama (AI_PROVIDER=ollama), "
                "чтобы модель сама назначила исполнителей и сформировала список."
            ),
        }

    def propose_gantt_schedule(
        self,
        project_context: str,
        tasks_snapshot: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        from datetime import date, timedelta

        out = []
        base = date.today()
        for i, row in enumerate(tasks_snapshot[:12]):
            key = row.get("task_key") or row.get("key")
            if not key:
                continue
            sp = int(row.get("story_points") or 1)
            sp = max(1, min(sp, 14))
            s = base + timedelta(days=i * 2)
            e = s + timedelta(days=sp - 1)
            out.append(
                {
                    "task_key": key,
                    "start": s.isoformat(),
                    "end": e.isoformat(),
                }
            )
        return {
            "items": out,
            "note": "Демо-расписание без LLM. Подключите Ollama для умного планирования.",
        }

    def run_markdown_task(self, task_name: str, prompt: str) -> str:
        return self.meta().message
