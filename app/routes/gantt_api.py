from datetime import date, datetime

from flask import Blueprint, jsonify, request

from ..extensions import csrf, db
from ..models import Project, Task, User
from ..services.gantt_dates import (
    compute_task_bar_range,
    frappe_end_exclusive,
    inclusive_end_from_frappe,
)
from ..utils import next_task_key

bp = Blueprint("gantt_api", __name__, url_prefix="/api/gantt")
csrf.exempt(bp)


def _task_to_bar(t: Task, project: Project) -> dict:
    start, end_inc = compute_task_bar_range(t, project)
    prog = (
        100
        if t.status == "done"
        else (45 if t.status in ("in_progress", "review") else 0)
    )
    return {
        "id": str(t.id),
        "name": f"{t.key}: {t.title}",
        "start": start.isoformat(),
        "end": frappe_end_exclusive(end_inc).isoformat(),
        "progress": prog,
        "dependencies": "",
        "meta": {
            "key": t.key,
            "story_points": t.story_points,
            "status": t.status,
        },
    }


@bp.route("/<int:project_id>/tasks", methods=["GET"])
def list_bars(project_id):
    project = Project.query.get_or_404(project_id)
    tasks = Task.query.filter_by(project_id=project.id).order_by(Task.id).all()
    return jsonify([_task_to_bar(t, project) for t in tasks])


def _parse_iso_date(s) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


@bp.route("/task/<int:task_id>", methods=["PATCH"])
def patch_task_dates(task_id):
    task = Task.query.get_or_404(task_id)
    data = request.get_json(silent=True) or {}
    start = _parse_iso_date(data.get("start"))
    end_excl = _parse_iso_date(data.get("end"))
    if not start or not end_excl:
        return jsonify({"error": "Нужны start и end (end — как в Frappe, эксклюзивный)"}), 400
    inc = inclusive_end_from_frappe(end_excl)
    if inc < start:
        return jsonify({"error": "Некорректный диапазон дат"}), 400
    task.start_date = start
    task.due_date = inc
    db.session.commit()
    return jsonify({"ok": True, "task_id": task.id})


@bp.route("/<int:project_id>/tasks", methods=["POST"])
def create_task(project_id):
    project = Project.query.get_or_404(project_id)
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()[:300]
    if not title:
        return jsonify({"error": "Нужен title"}), 400
    start = _parse_iso_date(data.get("start"))
    end_inc = _parse_iso_date(data.get("due_date") or data.get("end_inclusive"))
    if not start:
        start = project.start_date or date.today()
    if not end_inc:
        sp = data.get("story_points")
        try:
            d = max(1, int(sp)) if sp is not None else 1
        except (TypeError, ValueError):
            d = 1
        from datetime import timedelta

        end_inc = start + timedelta(days=d - 1)
    if end_inc < start:
        return jsonify({"error": "Срок раньше начала"}), 400

    allowed_pr = {"low", "medium", "high", "critical"}
    pr = (data.get("priority") or "medium").lower()
    if pr not in allowed_pr:
        pr = "medium"

    t = Task(
        project_id=project.id,
        key=next_task_key(project),
        title=title,
        description=(data.get("description") or "")[:8000],
        type_="task",
        status="todo",
        priority=pr,
        assignee_id=None,
        story_points=data.get("story_points") if data.get("story_points") not in ("", None) else None,
        start_date=start,
        due_date=end_inc,
    )
    if t.story_points is not None:
        try:
            t.story_points = int(t.story_points)
        except (TypeError, ValueError):
            t.story_points = None
    aid = data.get("assignee_id")
    if aid not in (None, ""):
        u = User.query.get(int(aid))
        if u:
            t.assignee_id = u.id
    db.session.add(t)
    db.session.commit()
    return jsonify({"ok": True, "task": {"id": t.id, "key": t.key}})


@bp.route("/<int:project_id>/apply-ai-schedule", methods=["POST"])
def apply_ai_schedule(project_id):
    project = Project.query.get_or_404(project_id)
    data = request.get_json(silent=True) or {}
    items = data.get("items")
    if not isinstance(items, list):
        return jsonify({"error": "Нужен массив items"}), 400
    by_key = {t.key: t for t in Task.query.filter_by(project_id=project.id).all()}
    updated = []
    for it in items[:40]:
        if not isinstance(it, dict):
            continue
        key = (it.get("task_key") or it.get("key") or "").strip()
        if key not in by_key:
            continue
        s = _parse_iso_date(it.get("start"))
        e = _parse_iso_date(it.get("end") or it.get("end_inclusive"))
        if not s or not e:
            continue
        if e < s:
            continue
        t = by_key[key]
        t.start_date = s
        t.due_date = e
        updated.append(t.key)
    db.session.commit()
    return jsonify({"updated": updated, "count": len(updated)})
