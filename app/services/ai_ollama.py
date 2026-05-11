import json
import urllib.error
import urllib.request
from typing import Any, Dict, List

from .ai_base import AIAgentMeta, BaseLocalAIAgent
from .llm_json import extract_json_object


class OllamaLocalAIAgent(BaseLocalAIAgent):
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.model = (model or "").strip()

    @property
    def provider_name(self) -> str:
        return "ollama"

    def _tags_payload(self) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}/api/tags", method="GET"
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _installed_model_names(self) -> list:
        try:
            data = self._tags_payload()
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError):
            return []

    def _model_is_installed(self, installed: list) -> bool:
        if not self.model:
            return False
        if self.model in installed:
            return True
        if ":" not in self.model:
            return any(n.split(":", 1)[0] == self.model for n in installed)
        return False

    def _resolve_model_for_generate(self, installed: list) -> str:
        if self.model in installed:
            return self.model
        if ":" not in self.model:
            candidates = [n for n in installed if n.split(":", 1)[0] == self.model]
            if candidates:
                return sorted(candidates)[0]
        return self.model

    def _post_generate(self, prompt: str) -> str:
        installed = self._installed_model_names()
        model = self._resolve_model_for_generate(installed)
        url = f"{self.base_url}/api/generate"
        body = json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "stream": False,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw_ok = resp.read().decode("utf-8")
            try:
                data = json.loads(raw_ok)
            except json.JSONDecodeError:
                return "Ollama вернула не-JSON ответ. Проверьте URL (должен быть Ollama, порт 11434)."
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                raw = e.read().decode("utf-8", errors="replace")
                if raw.strip().startswith("{"):
                    err = json.loads(raw).get("error")
                    if err:
                        detail = f"\n\nOllama: {err}"
            except (json.JSONDecodeError, OSError):
                pass
            if e.code == 404:
                names = self._installed_model_names()
                hint = (
                    f"\n\nПроверьте OLLAMA_MODEL в .env — имя должно совпадать с `ollama list` "
                    f"(например llama3.2:3b). У вас сейчас: «{self.model}»."
                )
                if names:
                    hint += f"\nУстановленные модели: {', '.join(names[:12])}"
                    if len(names) > 12:
                        hint += "…"
                return (
                    f"Ollama вернула 404 (модель или endpoint не найдены). "
                    f"Запрос шёл с именем «{model}».{detail}{hint}"
                )
            return f"Ошибка HTTP {e.code} при обращении к Ollama.{detail}"
        except urllib.error.URLError as e:
            return f"Сеть: не удалось вызвать Ollama ({e.reason or e})."
        return (data.get("response") or "").strip()

    def _reachable(self) -> bool:
        try:
            req = urllib.request.Request(
                f"{self.base_url}/api/tags", method="GET"
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status == 200
        except (urllib.error.URLError, OSError, TimeoutError):
            return False

    def meta(self) -> AIAgentMeta:
        if not self.model:
            return AIAgentMeta(
                provider="ollama",
                model=None,
                available=False,
                message="В .env не задана OLLAMA_MODEL.",
            )
        if not self._reachable():
            return AIAgentMeta(
                provider="ollama",
                model=self.model,
                available=False,
                message="Не удалось связаться с Ollama по указанному URL",
            )
        installed = self._installed_model_names()
        ok = self._model_is_installed(installed)
        if ok:
            return AIAgentMeta(
                provider="ollama",
                model=self.model,
                available=True,
                message="Ollama доступна, модель найдена в списке",
            )
        sample = ", ".join(installed[:8]) if installed else "нет"
        return AIAgentMeta(
            provider="ollama",
            model=self.model,
            available=False,
            message=(
                f"Модель «{self.model}» не найдена. Выполните ollama pull … "
                f"или поправьте OLLAMA_MODEL. Сейчас в системе: {sample}"
            ),
        )

    def suggest_subtasks(self, project_context: str, task_title: str) -> str:
        m = self.meta()
        if not m.available:
            return m.message
        prompt = (
            "Ты помощник в банковской ИС управления проектами. "
            "Предложи краткую декомпозицию задачи на подзадачи (маркированный список), "
            "учитывая комплаенс и документирование.\n"
            "Форматируй ответ в **markdown**: заголовки ##, списки, **важное** выделяй.\n\n"
            f"Контекст проекта:\n{project_context}\n\nЗадача:\n{task_title}\n"
        )
        return self._post_generate(prompt)

    def propose_subtasks_structured(
        self,
        project_context: str,
        parent_title: str,
        parent_description: str,
        team_users: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        m = self.meta()
        if not m.available:
            return {"items": [], "note": m.message}

        users_lines = "\n".join(
            (
                f"id={u.get('id')}: {u.get('full_name', '')}, "
                f"email={u.get('email', '')}, роль={u.get('role', '')}"
            )
            for u in team_users
        ) or "Исполнителей нет — для всех подзадач укажи assignee_id: null."

        schema_hint = (
            '{"items":['
            '{"title":"краткий заголовок","description":"1-2 предложения",'
            '"priority":"medium","assignee_id":1}'
            "]}"
        )

        prompt = (
            "Ты планировщик в банковской ИС управления проектами. "
            "Разбей родительскую задачу на 3–8 конкретных подзадач. "
            "Учитывай комплаенс, документирование, согласования.\n"
            "Для каждой подзадачи выбери исполнителя из списка по id (assignee_id) "
            "или null, если некому назначить. priority только: low, medium, high, critical.\n\n"
            f"Контекст проекта:\n{project_context}\n\n"
            f"Родительская задача:\nЗаголовок: {parent_title}\n"
            f"Описание: {parent_description or '—'}\n\n"
            f"Участники команды (используй только эти id):\n{users_lines}\n\n"
            "Ответь ТОЛЬКО одним JSON-объектом без пояснений и без markdown, форма:\n"
            f"{schema_hint}\n"
        )

        raw = self._post_generate(prompt)
        if raw.startswith("Ollama ") or raw.startswith("Сеть:") or raw.startswith("Ошибка HTTP"):
            return {"items": [], "note": raw}

        parsed = extract_json_object(raw)
        if not parsed or not isinstance(parsed.get("items"), list):
            return {
                "items": [],
                "note": "Модель вернула ответ без ожидаемого JSON. Попробуйте ещё раз или смените модель.",
                "raw_preview": (raw[:1200] + "…") if len(raw) > 1200 else raw,
            }

        return {"items": parsed["items"], "note": None}

    def propose_gantt_schedule(
        self,
        project_context: str,
        tasks_snapshot: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        m = self.meta()
        if not m.available:
            return {"items": [], "note": m.message}

        lines = "\n".join(
            (
                f"- {row.get('task_key')}: {row.get('title')} | статус={row.get('status')} | "
                f"СП={row.get('story_points')} | исполнитель={row.get('assignee')} | "
                f"текущий старт={row.get('start_date')} | дедлайн={row.get('due_date')}"
            )
            for row in tasks_snapshot[:40]
        )
        schema = (
            '{"items":[{"task_key":"PROJ-1","start":"2026-04-01","end":"2026-04-05"}]}'
        )
        prompt = (
            "Ты планировщик сроков в банковском проекте. По списку задач предложи "
            "реалистичные даты для диаграммы Ганта. Правило: **1 story point = 1 рабочий день = 8 ч** "
            "(длительность в днях не меньше числа СП, если СП указан). "
            "Даты в формате YYYY-MM-DD. Поле **end** — последний день работ (включительно). "
            "Учитывай зависимости логически (сначала аналитика/комплаенс, потом разработка). "
            "Не выдумывай новые ключи задач — только из списка.\n\n"
            f"Контекст проекта:\n{project_context}\n\nЗадачи:\n{lines}\n\n"
            "Ответь ТОЛЬКО одним JSON без markdown:\n"
            f"{schema}\n"
        )
        raw = self._post_generate(prompt)
        if raw.startswith("Ollama ") or raw.startswith("Сеть:") or raw.startswith("Ошибка HTTP"):
            return {"items": [], "note": raw}

        parsed = extract_json_object(raw)
        if not parsed or not isinstance(parsed.get("items"), list):
            return {
                "items": [],
                "note": "Не удалось разобрать JSON расписания. Повторите запрос.",
                "raw_preview": (raw[:1200] + "…") if len(raw) > 1200 else raw,
            }
        return {"items": parsed["items"], "note": None}

    def summarize_project(
        self, name: str, description: str, tasks: List[Dict[str, Any]]
    ) -> str:
        m = self.meta()
        if not m.available:
            return m.message
        lines = "\n".join(
            f"- [{t.get('key')}] {t.get('title')} ({t.get('status')})" for t in tasks[:40]
        )
        prompt = (
            "Сделай краткое резюме проекта для руководства банка (5–8 предложений): "
            "цели, риски, статус, что в работе.\n"
            "Используй **markdown**: заголовок ## Резюме, подзаголовки ###, списки, **ключевые цифры**.\n\n"
            f"Название: {name}\nОписание: {description}\nЗадачи:\n{lines}\n"
        )
        return self._post_generate(prompt)

    def run_markdown_task(self, task_name: str, prompt: str) -> str:
        m = self.meta()
        if not m.available:
            return m.message
        return self._post_generate(prompt)
