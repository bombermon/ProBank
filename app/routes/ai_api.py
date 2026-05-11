from dataclasses import asdict

from flask import Blueprint, jsonify, request

from ..extensions import csrf, db
from ..models import Project, Task, User
from ..services import get_ai_agent
from ..services.probank_assistant import run_assistant_action
from ..services.proposed_tasks import normalize_proposed_items
from ..utils import next_task_key

bp = Blueprint("ai_api", __name__)
csrf.exempt(bp)


@bp.route("/ai/status", methods=["GET"])
def ai_status():
    agent = get_ai_agent()
    m = agent.meta()
    return jsonify(
        {
            "provider": m.provider,
            "model": m.model,
            "available": m.available,
            "message": m.message,
        }
    )


@bp.route("/assistant/run", methods=["POST"])
def assistant_run():
    try:
        data = request.get_json(silent=True) or {}
        context_type = (data.get("context_type") or "").strip()
        context_id = data.get("context_id")
        action_key = (data.get("action") or "").strip()
        filters = data.get("filters") if isinstance(data.get("filters"), dict) else {}
        result = run_assistant_action(
            context_type=context_type,
            context_id=int(context_id) if context_id not in (None, "", 0, "0") else None,
            action_key=action_key,
            filters=filters,
        )
        db.session.commit()
        return jsonify(result)
    except ValueError as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@bp.route("/ai/suggest-subtasks", methods=["POST"])
def ai_suggest_subtasks():
    try:
        data = request.get_json(silent=True) or {}
        project_id = data.get("project_id")
        task_title = (data.get("task_title") or "").strip()
        if not project_id or not task_title:
            return jsonify({"error": "Нужны project_id и task_title"}), 400
        project = Project.query.get_or_404(int(project_id))
        ctx = f"{project.name}\n{project.description or ''}\nБюджет: {project.budget_amount} {project.currency}"
        agent = get_ai_agent()
        text = agent.suggest_subtasks(ctx, task_title)
        return jsonify({"text": text, "meta": asdict(agent.meta())})
    except Exception as e:
        return jsonify({"error": str(e), "text": "", "meta": {}}), 500


@bp.route("/ai/summarize-project", methods=["POST"])
def ai_summarize_project():
    try:
        data = request.get_json(silent=True) or {}
        project_id = data.get("project_id")
        if not project_id:
            return jsonify({"error": "Нужен project_id"}), 400
        project = Project.query.get_or_404(int(project_id))
        tasks = Task.query.filter_by(project_id=project.id).all()
        payload = [
            {"key": t.key, "title": t.title, "status": t.status, "priority": t.priority}
            for t in tasks
        ]
        agent = get_ai_agent()
        text = agent.summarize_project(
            project.name, project.description or "", payload
        )
        return jsonify({"text": text, "meta": asdict(agent.meta())})
    except Exception as e:
        return jsonify({"error": str(e), "text": "", "meta": {}}), 500


@bp.route("/ai/propose-structured-subtasks", methods=["POST"])
def ai_propose_structured_subtasks():
    try:
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id")
        if not task_id:
            return jsonify({"error": "Нужен task_id"}), 400
        parent = Task.query.get_or_404(int(task_id))
        project = parent.project
        ctx = (
            f"{project.name}\n{project.description or ''}\n"
            f"Бюджет: {project.budget_amount} {project.currency}"
        )
        users = User.query.order_by(User.full_name).all()
        team = [
            {
                "id": u.id,
                "full_name": u.full_name,
                "email": u.email,
                "role": u.role,
            }
            for u in users
        ]
        valid_ids = {u.id for u in users}
        agent = get_ai_agent()
        raw = agent.propose_subtasks_structured(
            ctx,
            parent.title,
            parent.description or "",
            team,
        )
        items_in = raw.get("items") if isinstance(raw, dict) else []
        normalized = normalize_proposed_items(items_in, valid_ids)
        return jsonify(
            {
                "items": normalized,
                "note": raw.get("note") if isinstance(raw, dict) else None,
                "raw_preview": raw.get("raw_preview")
                if isinstance(raw, dict)
                else None,
                "meta": asdict(agent.meta()),
                "parent_task_id": parent.id,
                "project_id": project.id,
            }
        )
    except Exception as e:
        return jsonify({"error": str(e), "items": [], "meta": {}}), 500


@bp.route("/ai/create-selected-subtasks", methods=["POST"])
def ai_create_selected_subtasks():
    try:
        data = request.get_json(silent=True) or {}
        parent_task_id = data.get("parent_task_id")
        project_id = data.get("project_id")
        items = data.get("items")
        if not parent_task_id or not project_id:
            return jsonify({"error": "Нужны parent_task_id и project_id"}), 400
        if not isinstance(items, list) or not items:
            return jsonify({"error": "Список items пуст"}), 400

        parent = Task.query.get_or_404(int(parent_task_id))
        project = Project.query.get_or_404(int(project_id))
        if parent.project_id != project.id:
            return jsonify({"error": "Задача не из этого проекта"}), 400

        users = User.query.all()
        valid_ids = {u.id for u in users}
        normalized = normalize_proposed_items(items, valid_ids, max_items=30)
        if not normalized:
            return jsonify({"error": "Нет корректных задач для создания"}), 400

        created = []
        for it in normalized:
            key = next_task_key(project)
            t = Task(
                project_id=project.id,
                parent_task_id=parent.id,
                key=key,
                title=it["title"],
                description=it["description"],
                type_="task",
                status="todo",
                priority=it["priority"],
                assignee_id=it["assignee_id"],
            )
            db.session.add(t)
            db.session.flush()
            created.append({"id": t.id, "key": t.key, "title": t.title})

        db.session.commit()
        return jsonify({"created": created, "count": len(created)})
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e), "created": []}), 500


@bp.route("/ai/gantt-suggest", methods=["POST"])
def ai_gantt_suggest():
    try:
        data = request.get_json(silent=True) or {}
        project_id = data.get("project_id")
        if not project_id:
            return jsonify({"error": "Нужен project_id"}), 400
        project = Project.query.get_or_404(int(project_id))
        tasks = Task.query.filter_by(project_id=project.id).order_by(Task.id).all()
        ctx = (
            f"{project.name}\n{project.description or ''}\n"
            f"Период проекта: {project.start_date or '—'} — {project.end_date or '—'}"
        )
        snap = []
        for t in tasks:
            snap.append(
                {
                    "task_key": t.key,
                    "title": t.title,
                    "status": t.status,
                    "story_points": t.story_points,
                    "assignee": t.assignee.full_name if t.assignee else None,
                    "start_date": t.start_date.isoformat() if t.start_date else None,
                    "due_date": t.due_date.isoformat() if t.due_date else None,
                }
            )
        agent = get_ai_agent()
        raw = agent.propose_gantt_schedule(ctx, snap)
        return jsonify(
            {
                "items": raw.get("items") if isinstance(raw, dict) else [],
                "note": raw.get("note") if isinstance(raw, dict) else None,
                "raw_preview": raw.get("raw_preview")
                if isinstance(raw, dict)
                else None,
                "meta": asdict(agent.meta()),
            }
        )
    except Exception as e:
        return jsonify({"error": str(e), "items": [], "meta": {}}), 500
