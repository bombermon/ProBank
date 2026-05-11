from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from flask import url_for
from sqlalchemy.orm import selectinload

from ..lookups import (
    APPROVAL_TYPE_LABELS,
    PRIORITY_LABELS,
    ROLE_LABELS,
    STATUS_LABELS,
)
from ..models import (
    ChangeRequest,
    CommitteeAssignment,
    CommitteeDecision,
    DocumentAttachment,
    Initiative,
    Project,
    ProjectApproval,
    ProjectClosure,
    Remark,
    Task,
    User,
)
from .committee_assignments import assignment_effective_status
from ..utils import remark_effective_status

QUEUE_STATUS_ORDER = [
    "new",
    "todo",
    "in_progress",
    "overdue",
    "review",
    "pending",
    "in_review",
    "approved",
    "rework",
    "draft",
    "implemented",
    "done",
    "completed",
    "resolved",
    "removed",
    "rejected",
    "closed",
]
PRIORITY_ORDER = ["critical", "high", "medium", "low"]
ROLE_ORDER = [
    "project_manager",
    "it_manager",
    "finance",
    "business",
    "project_office",
    "participant",
    "administrator",
]
KIND_DEFINITIONS = [
    ("project_task", "Выполнить проектную задачу", "bank"),
    ("validation_check", "Проверить задачу на валидации", "sky"),
    ("control_point_confirm", "Подтвердить контрольную точку", "violet"),
    ("milestone_confirm", "Подтвердить веху", "violet"),
    ("effect_confirm", "Подтвердить эффект", "emerald"),
    ("approval_opening", "Согласовать открытие проекта", "amber"),
    ("approval_change", "Согласовать изменение проекта", "amber"),
    ("approval_closure", "Согласовать закрытие проекта", "amber"),
    ("rework_materials", "Доработать материалы по замечанию", "red"),
    ("remark_resolution", "Отработать замечание", "red"),
    ("committee_materials", "Подготовить материалы к коллегиальному органу", "bank"),
    ("committee_assignment", "Поручение коллегиального органа", "violet"),
    ("decision_ack", "Ознакомиться с решением коллегиального органа", "slate"),
]
DUE_WINDOW_OPTIONS = [
    ("all", "Все сроки"),
    ("today", "Только сегодня"),
    ("tomorrow", "На завтра"),
    ("week", "Ближайшие 7 дней"),
    ("no_due", "Без срока"),
]
QUICK_VIEWS = [
    ("all", "Все мои задачи"),
    ("overdue", "Только просроченные"),
    ("approval", "Только согласование"),
    ("assignments", "Только поручения"),
    ("validation", "Только валидация"),
    ("high_priority", "Высокий приоритет"),
]
ACTIVE_APPROVAL_STATUSES = {"pending", "in_review", "rework"}
QUEUE_CHANGE_STATUSES = {"draft", "review", "approved"}
QUEUE_CLOSURE_STATUSES = {"draft", "review", "approved"}
OPENING_PROJECT_STATUSES = {"internal_review", "office_review", "committee_review"}
DECISION_QUEUE_STATUSES = {"approved", "rework", "rejected"}
DONE_STATUSES = {"done", "completed", "resolved", "approved", "implemented", "removed", "closed"}
APPROVAL_ROLE_MAP = {
    "finance": "finance",
    "business": "business",
    "project_office": "project_office",
}
KIND_MAP = {key: {"label": label, "tone": tone} for key, label, tone in KIND_DEFINITIONS}


def build_task_queue(args, current_user=None):
    users = User.query.order_by(User.full_name).all()
    role_user_map = _build_role_user_map(users)
    selected_user = _resolve_selected_user(args, users, current_user)

    initiatives = Initiative.query.order_by(Initiative.code).all()
    tasks = (
        Task.query.options(
            selectinload(Task.project).selectinload(Project.initiative),
            selectinload(Task.assignee),
            selectinload(Task.comments),
            selectinload(Task.parent_task),
        )
        .order_by(Task.updated_at.desc(), Task.id.desc())
        .all()
    )
    approvals = (
        ProjectApproval.query.options(
            selectinload(ProjectApproval.project).selectinload(Project.initiative)
        )
        .order_by(ProjectApproval.updated_at.desc(), ProjectApproval.id.desc())
        .all()
    )
    changes = (
        ChangeRequest.query.options(
            selectinload(ChangeRequest.project).selectinload(Project.initiative)
        )
        .order_by(ChangeRequest.updated_at.desc(), ChangeRequest.id.desc())
        .all()
    )
    closures = (
        ProjectClosure.query.options(
            selectinload(ProjectClosure.project).selectinload(Project.initiative)
        )
        .order_by(ProjectClosure.updated_at.desc(), ProjectClosure.id.desc())
        .all()
    )
    assignments = (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .order_by(CommitteeAssignment.updated_at.desc(), CommitteeAssignment.id.desc())
        .all()
    )
    remarks = (
        Remark.query.options(
            selectinload(Remark.author),
            selectinload(Remark.assignee),
            selectinload(Remark.project).selectinload(Project.initiative),
            selectinload(Remark.initiative),
            selectinload(Remark.output),
        )
        .order_by(Remark.updated_at.desc(), Remark.id.desc())
        .all()
    )
    decisions = CommitteeDecision.query.order_by(
        CommitteeDecision.created_at.desc(),
        CommitteeDecision.id.desc(),
    ).all()

    attachment_counts = Counter(
        row.entity_id
        for row in DocumentAttachment.query.filter_by(entity_type="task").all()
    )

    change_map = {item.id: item for item in changes}
    closure_map = {item.id: item for item in closures}
    initiative_map = {item.id: item for item in initiatives}
    project_map = {task.project_id: task.project for task in tasks}
    for approval in approvals:
        project_map.setdefault(approval.project_id, approval.project)
    for change in changes:
        project_map.setdefault(change.project_id, change.project)
    for closure in closures:
        project_map.setdefault(closure.project_id, closure.project)

    latest_decisions = _latest_decision_map(decisions)
    all_items = []

    for task in tasks:
        item = _task_item(task, attachment_counts.get(task.id, 0))
        if item:
            all_items.append(item)

    for approval in approvals:
        if approval.status not in ACTIVE_APPROVAL_STATUSES:
            continue
        owner = _pick_user_for_role(
            role_user_map,
            APPROVAL_ROLE_MAP.get(approval.approval_type),
        )
        item = _approval_item(approval, owner)
        if item:
            all_items.append(item)

    for change in changes:
        item = _change_item(
            change,
            latest_decisions.get(("change_request", change.id)),
            role_user_map,
        )
        if item:
            all_items.append(item)

    for closure in closures:
        item = _closure_item(
            closure,
            latest_decisions.get(("closure", closure.id)),
            role_user_map,
        )
        if item:
            all_items.append(item)

    for assignment in assignments:
        item = _committee_assignment_item(assignment)
        if item:
            all_items.append(item)

    for remark in remarks:
        item = _remark_item(remark, change_map=change_map, closure_map=closure_map)
        if item:
            all_items.append(item)

    for decision in decisions:
        item = _decision_item(
            decision,
            latest_decisions=latest_decisions,
            role_user_map=role_user_map,
            project_map=project_map,
            initiative_map=initiative_map,
            change_map=change_map,
            closure_map=closure_map,
        )
        if item:
            all_items.append(item)

    if current_user is None and not (args.get("demo_user_id") or "").strip():
        selected_user = _best_demo_user(all_items, users)

    selected_demo_user = None if current_user else selected_user
    base_items = _apply_persona_filter(all_items, selected_user, current_user)
    filters = _build_filters(args, base_items, users, selected_demo_user, current_user)
    filtered_items = [item for item in base_items if _item_matches(item, filters["selected"])]
    filtered_items.sort(key=_sort_key)

    return {
        "summary": _build_summary(base_items, filtered_items, selected_user, current_user),
        "filters": filters,
        "kpis": _build_kpis(filtered_items),
        "quick_views": _build_quick_views(args, base_items),
        "attention": _build_attention(filtered_items),
        "groupings": _build_groupings(filtered_items),
        "items": filtered_items,
        "empty_state": _build_empty_state(filtered_items, filters["has_active_filters"]),
    }


def _build_role_user_map(users):
    role_user_map = defaultdict(list)
    for user in users:
        role_user_map[user.role].append(user)
    return role_user_map


def _resolve_selected_user(args, users, current_user):
    if current_user is not None:
        return current_user

    user_map = {str(user.id): user for user in users}
    requested_id = (args.get("demo_user_id") or "").strip()
    if requested_id == "all":
        return None
    if requested_id and requested_id in user_map:
        return user_map[requested_id]

    project_managers = [user for user in users if user.role == "project_manager"]
    if project_managers:
        return project_managers[0]
    return users[0] if users else None


def _best_demo_user(items, users):
    if not users:
        return None

    open_counts = Counter()
    for item in items:
        if item.get("is_done"):
            continue
        owner_id = item.get("owner_id")
        if owner_id:
            open_counts[owner_id] += _priority_weight(item.get("priority")) + 1

    if open_counts:
        best_id = open_counts.most_common(1)[0][0]
        return next((user for user in users if user.id == best_id), None)
    return users[0]


def _apply_persona_filter(items, selected_user, current_user):
    if current_user is None and selected_user is None:
        return list(items)
    actor = current_user or selected_user
    if actor is None:
        return list(items)

    scoped_items = []
    for item in items:
        if item.get("owner_id") == actor.id:
            scoped_items.append(item)
            continue
        if item.get("owner_role") == actor.role:
            scoped_items.append(item)
            continue
        if actor.role == "project_office" and item.get("kind") == "validation_check":
            scoped_items.append(item)
            continue
        if actor.id in item.get("watcher_ids", []):
            scoped_items.append(item)
    return scoped_items


def _build_filters(args, items, users, selected_demo_user, current_user):
    status_options = _option_rows(
        sorted({item["status"] for item in items}, key=_status_sort_key),
        STATUS_LABELS,
    )
    kind_options = [
        {"value": value, "label": KIND_MAP.get(value, {}).get("label", value)}
        for value in sorted({item["kind"] for item in items}, key=_kind_sort_key)
    ]
    project_options = _project_options(items)
    initiative_options = _initiative_options(items)
    assignee_options = _assignee_options(items)
    role_options = _role_options(items)
    priority_options = _priority_options(items)

    status = _sanitize_choice(args.get("status"), {item["value"] for item in status_options})
    kind = _sanitize_choice(args.get("kind"), {item["value"] for item in kind_options})
    project_id = _sanitize_choice(args.get("project_id"), {item["value"] for item in project_options})
    initiative_id = _sanitize_choice(
        args.get("initiative_id"),
        {item["value"] for item in initiative_options},
    )
    assignee_id = _sanitize_choice(args.get("assignee_id"), {item["value"] for item in assignee_options})
    role = _sanitize_choice(args.get("role"), {item["value"] for item in role_options})
    priority = _sanitize_choice(args.get("priority"), {item["value"] for item in priority_options})

    due_window = (args.get("due_window") or "all").strip()
    if due_window not in {value for value, _ in DUE_WINDOW_OPTIONS}:
        due_window = "all"

    overdue = (args.get("overdue") or "all").strip()
    if overdue not in {"all", "yes", "no"}:
        overdue = "all"

    quick_view = (args.get("quick_view") or "all").strip()
    if quick_view not in {value for value, _ in QUICK_VIEWS}:
        quick_view = "all"

    q = (args.get("q") or "").strip()[:120]
    demo_user_id = "all"
    if current_user is None:
        requested_demo_user = (args.get("demo_user_id") or "").strip()
        if requested_demo_user == "all":
            demo_user_id = "all"
        elif selected_demo_user is not None:
            demo_user_id = str(selected_demo_user.id)
        elif requested_demo_user:
            demo_user_id = requested_demo_user

    active_filters = []
    if q:
        active_filters.append({"label": f"Поиск: {q}", "tone": "slate"})
    if status != "all":
        active_filters.append({"label": STATUS_LABELS.get(status, status), "tone": "bank"})
    if kind != "all":
        active_filters.append({"label": KIND_MAP.get(kind, {}).get("label", kind), "tone": "violet"})
    if project_id != "all":
        project = next((item for item in project_options if item["value"] == project_id), None)
        if project:
            active_filters.append({"label": f"Проект: {project['label']}", "tone": "bank"})
    if initiative_id != "all":
        initiative = next(
            (item for item in initiative_options if item["value"] == initiative_id),
            None,
        )
        if initiative:
            active_filters.append({"label": f"Инициатива: {initiative['label']}", "tone": "sky"})
    if assignee_id != "all":
        assignee = next((item for item in assignee_options if item["value"] == assignee_id), None)
        if assignee:
            active_filters.append({"label": f"Ответственный: {assignee['label']}", "tone": "emerald"})
    if role != "all":
        active_filters.append({"label": ROLE_LABELS.get(role, role), "tone": "amber"})
    if due_window != "all":
        active_filters.append({"label": dict(DUE_WINDOW_OPTIONS)[due_window], "tone": "slate"})
    if overdue == "yes":
        active_filters.append({"label": "Только просроченные", "tone": "red"})
    if overdue == "no":
        active_filters.append({"label": "Без просрочки", "tone": "emerald"})
    if priority != "all":
        active_filters.append({"label": PRIORITY_LABELS.get(priority, priority), "tone": "amber"})

    if quick_view != "all":
        quick_label = next((label for value, label in QUICK_VIEWS if value == quick_view), quick_view)
        active_filters.append({"label": quick_label, "tone": "bank"})

    demo_users = []
    if current_user is None:
        demo_users.append({"value": "all", "label": "Все сотрудники"})
        demo_users.extend(
            {
                "value": str(user.id),
                "label": f"{user.full_name} · {ROLE_LABELS.get(user.role, user.role)}",
            }
            for user in users
        )

    return {
        "demo_mode": current_user is None,
        "selected": {
            "q": q,
            "demo_user_id": demo_user_id,
            "status": status,
            "kind": kind,
            "project_id": project_id,
            "initiative_id": initiative_id,
            "assignee_id": assignee_id,
            "role": role,
            "due_window": due_window,
            "overdue": overdue,
            "priority": priority,
            "quick_view": quick_view,
        },
        "options": {
            "demo_users": demo_users,
            "statuses": status_options,
            "kinds": kind_options,
            "projects": project_options,
            "initiatives": initiative_options,
            "assignees": assignee_options,
            "roles": role_options,
            "due_windows": [{"value": value, "label": label} for value, label in DUE_WINDOW_OPTIONS],
            "priorities": priority_options,
        },
        "active_filters": active_filters,
        "has_active_filters": bool(active_filters),
    }


def _option_rows(values, labels):
    return [{"value": value, "label": labels.get(value, value)} for value in values]


def _project_options(items):
    rows = {}
    for item in items:
        if not item.get("project_id"):
            continue
        rows[str(item["project_id"])] = {
            "value": str(item["project_id"]),
            "label": item.get("project_code") or "Без кода",
            "note": item.get("project_name") or "Без названия",
        }
    return [rows[key] for key in sorted(rows, key=lambda key: (rows[key]["label"], rows[key]["note"]))]


def _initiative_options(items):
    rows = {}
    for item in items:
        if not item.get("initiative_id"):
            continue
        rows[str(item["initiative_id"])] = {
            "value": str(item["initiative_id"]),
            "label": item.get("initiative_code") or "Без кода",
            "note": item.get("initiative_name") or "Без названия",
        }
    return [rows[key] for key in sorted(rows, key=lambda key: (rows[key]["label"], rows[key]["note"]))]


def _assignee_options(items):
    rows = {}
    for item in items:
        if not item.get("owner_id"):
            continue
        rows[str(item["owner_id"])] = {
            "value": str(item["owner_id"]),
            "label": item.get("owner_name") or "Не назначен",
            "note": ROLE_LABELS.get(item.get("owner_role"), item.get("owner_role") or "Роль не указана"),
        }
    return [rows[key] for key in sorted(rows, key=lambda key: (rows[key]["label"], rows[key]["note"]))]


def _role_options(items):
    roles = [item for item in ROLE_ORDER if any(task["owner_role"] == item for task in items)]
    return [{"value": role, "label": ROLE_LABELS.get(role, role)} for role in roles]


def _priority_options(items):
    priorities = [item for item in PRIORITY_ORDER if any(task["priority"] == item for task in items)]
    return [{"value": priority, "label": PRIORITY_LABELS.get(priority, priority)} for priority in priorities]


def _sanitize_choice(value, allowed):
    value = (value or "all").strip()
    return value if value in allowed else "all"


def _build_summary(base_items, filtered_items, selected_user, current_user):
    persona = selected_user.full_name if selected_user else "Все сотрудники"
    if current_user is not None:
        persona = current_user.full_name

    active_items = [item for item in filtered_items if not item.get("is_done")]
    assignments = sum(1 for item in filtered_items if item["kind"] == "committee_assignment")
    approvals = sum(1 for item in filtered_items if item["kind"].startswith("approval_"))
    remarks = sum(1 for item in filtered_items if item["kind"] == "remark_resolution")
    project_tasks = sum(
        1
        for item in filtered_items
        if item["kind"]
        in {"project_task", "validation_check", "control_point_confirm", "milestone_confirm", "effect_confirm"}
    )
    outputs = sum(
        1
        for item in filtered_items
        if item["kind"] in {"committee_materials", "rework_materials", "decision_ack"}
    )

    if current_user is None:
        mode_note = (
            "Экран работает в безопасном демонстрационном режиме: сотрудник выбирается фильтром, "
            "а серверная view-model уже готова к подмене demo-пользователя на будущий current_user."
        )
    else:
        mode_note = "Экран работает в персональном режиме текущего пользователя."

    coverage = (
        f"{len(filtered_items)} элементов в очереди"
        f" · {len(active_items)} активных"
        f" · {sum(1 for item in filtered_items if item['is_overdue'])} просроченных"
    )

    return {
        "title": "Мои задачи",
        "subtitle": (
            "Единая рабочая очередь сотрудника по проектным задачам, согласованиям, "
            "материалам к коллегиальным органам, решениям, замечаниям и реальным поручениям КО."
        ),
        "persona": persona,
        "coverage": coverage,
        "mode_note": mode_note,
        "data_points": [
            {"label": "Проектные задачи", "value": project_tasks},
            {"label": "Согласования", "value": approvals},
            {"label": "Замечания", "value": remarks},
            {"label": "Поручения КО", "value": assignments},
            {"label": "Выходы и решения", "value": outputs},
        ],
    }


def _build_kpis(items):
    working_statuses = {"new", "todo", "in_progress", "pending", "in_review", "draft"}
    approval_kinds = {"approval_opening", "approval_change", "approval_closure"}
    today = date.today()

    return [
        _kpi("Всего задач", len(items), "Все элементы рабочей очереди по выбранному срезу", "bank"),
        _kpi(
            "Задач в работе",
            sum(1 for item in items if item["status"] in working_statuses and not item["is_done"]),
            "Открытые элементы с активным исполнением",
            "emerald",
        ),
        _kpi(
            "На валидации",
            sum(1 for item in items if item["kind"] == "validation_check"),
            "Задачи, переданные на подтверждение результата",
            "sky",
        ),
        _kpi(
            "Подтверждено",
            sum(1 for item in items if item["status"] in DONE_STATUSES),
            "Исполненные, закрытые и подтвержденные элементы",
            "slate",
        ),
        _kpi(
            "Просрочено",
            sum(1 for item in items if item["is_overdue"]),
            "Элементы с нарушенным сроком",
            "red",
        ),
        _kpi(
            "На согласовании",
            sum(1 for item in items if item["kind"] in approval_kinds),
            "Рабочие шаги согласования по проектным контурам",
            "amber",
        ),
        _kpi(
            "Высокий приоритет",
            sum(1 for item in items if item["priority"] in {"high", "critical"}),
            "Элементы с повышенным управленческим приоритетом",
            "violet",
        ),
        _kpi(
            "Требует внимания сегодня",
            sum(
                1
                for item in items
                if item["is_overdue"]
                or item.get("due_date") == today
                or (
                    item["kind"] in approval_kinds
                    and item["status"] in {"pending", "rework"}
                )
            ),
            "Просрочка, срок на сегодня и согласования с замечаниями",
            "red",
        ),
    ]


def _build_quick_views(args, base_items):
    query = {key: value for key, value in args.items() if key != "quick_view"}
    views = []
    for value, label in QUICK_VIEWS:
        count = sum(1 for item in base_items if _matches_quick_view(item, value))
        query["quick_view"] = value
        views.append(
            {
                "value": value,
                "label": label,
                "count": count,
                "url": url_for("tasks.index", **query),
            }
        )
    return views


def _build_attention(items):
    ranked = [
        item
        for item in items
        if item["is_overdue"]
        or _is_due_today(item)
        or _is_due_tomorrow(item)
        or item["kind"].startswith("approval_")
        or item["priority"] in {"high", "critical"}
        or item.get("has_remarks")
    ]
    ranked.sort(key=_sort_key)
    return ranked[:8]


def _build_groupings(items):
    return {
        "by_type": _type_group(items),
        "by_status": _status_group(items),
        "by_project": _project_group(items),
    }


def _build_empty_state(items, has_active_filters):
    if items:
        return None
    if has_active_filters:
        return "По выбранным фильтрам рабочая очередь пуста. Измените срез или сбросьте фильтры."
    return "Для выбранного сотрудника пока нет открытых задач, поручений и согласований."


def _task_item(task, attachment_count):
    kind = _classify_task_kind(task)
    status = task.status or "todo"
    is_overdue = bool(task.due_date and task.due_date < date.today() and status != "done")
    health_label, health_tone = _health_from_due(
        task.due_date,
        status=status,
        is_overdue=is_overdue,
    )
    context_bits = []
    if task.description:
        context_bits.append(_truncate(task.description, 120))
    if task.story_points:
        context_bits.append(f"{task.story_points} СП")
    if attachment_count:
        context_bits.append(f"{attachment_count} влож.")
    if task.comments:
        context_bits.append(f"{len(task.comments)} комм.")

    return _base_item(
        kind=kind,
        title=f"{task.key} · {task.title}",
        primary_url=url_for("tasks.detail", task_id=task.id),
        primary_label="Карточка задачи",
        status=status,
        priority=task.priority or "medium",
        due_date=task.due_date,
        owner=task.assignee,
        owner_role=task.assignee.role if task.assignee else None,
        owner_name=task.assignee.full_name if task.assignee else "Не назначен",
        project=task.project,
        initiative=task.project.initiative if task.project else None,
        context=" · ".join(context_bits) or "Операционная задача проекта.",
        source_hint=f"Задача проекта · {task.key}",
        related=_task_related(task),
        is_overdue=is_overdue,
        health_label=health_label,
        health_tone=health_tone,
        is_done=status == "done",
        updated_at=task.updated_at,
        entity_type="task",
        entity_id=task.id,
        has_remarks=bool(task.comments),
    )


def _approval_item(approval, owner):
    kind = _classify_approval_kind(approval.project)
    primary_url, primary_label, related = _approval_links(approval, kind)
    status = approval.status or "pending"
    priority = "high" if status == "rework" else "medium"
    context = approval.comment or f"{APPROVAL_TYPE_LABELS.get(approval.approval_type, approval.approval_type)} ожидает реакции."
    health_label = "Есть замечания" if status == "rework" else "На согласовании"
    health_tone = "red" if status == "rework" else "amber"

    return _base_item(
        kind=kind,
        title=f"{APPROVAL_TYPE_LABELS.get(approval.approval_type, approval.approval_type)} · {approval.project.code}",
        primary_url=primary_url,
        primary_label=primary_label,
        status=status,
        priority=priority,
        due_date=None,
        owner=owner,
        owner_role=owner.role if owner else APPROVAL_ROLE_MAP.get(approval.approval_type),
        owner_name=owner.full_name if owner else APPROVAL_TYPE_LABELS.get(approval.approval_type, "Не назначен"),
        project=approval.project,
        initiative=approval.project.initiative if approval.project else None,
        context=context,
        source_hint=f"Согласование · {APPROVAL_TYPE_LABELS.get(approval.approval_type, approval.approval_type)}",
        related=related,
        is_overdue=False,
        health_label=health_label,
        health_tone=health_tone,
        is_done=False,
        updated_at=approval.updated_at,
        entity_type="approval",
        entity_id=approval.id,
        has_remarks=bool(approval.comment or status == "rework"),
    )


def _change_item(change, latest_decision, role_user_map):
    if change.status not in QUEUE_CHANGE_STATUSES:
        return None

    owner = _pick_user_for_role(role_user_map, "project_manager")
    kind = "rework_materials" if latest_decision and latest_decision.status == "rework" else "committee_materials"
    due_date = latest_decision.meeting_date if latest_decision and latest_decision.meeting_date else None
    is_overdue = bool(due_date and due_date < date.today() and change.status != "implemented")
    health_label, health_tone = _health_from_due(
        due_date,
        status=change.status,
        is_overdue=is_overdue,
        default_label="К повторному рассмотрению" if kind == "rework_materials" else "Материалы в работе",
        default_tone="red" if kind == "rework_materials" else "bank",
    )
    context = _change_context(change, latest_decision)

    return _base_item(
        kind=kind,
        title=f"{change.code} · {change.title}",
        primary_url=url_for("changes.detail", change_id=change.id),
        primary_label="Карточка изменения",
        status=change.status or "draft",
        priority="high" if kind == "rework_materials" else "medium",
        due_date=due_date,
        owner=owner,
        owner_role=owner.role if owner else "project_manager",
        owner_name=owner.full_name if owner else "Руководитель проекта",
        project=change.project,
        initiative=change.project.initiative if change.project else None,
        context=context,
        source_hint=f"Запрос на изменение · {change.code}",
        related={
            "url": url_for("projects.detail", project_id=change.project_id, tab="documents"),
            "label": "Карточка проекта",
        },
        is_overdue=is_overdue,
        health_label=health_label,
        health_tone=health_tone,
        is_done=change.status == "implemented",
        updated_at=change.updated_at,
        entity_type="change_request",
        entity_id=change.id,
        has_remarks=bool(latest_decision and latest_decision.status == "rework"),
    )


def _closure_item(closure, latest_decision, role_user_map):
    if closure.status not in QUEUE_CLOSURE_STATUSES:
        return None

    owner = _pick_user_for_role(role_user_map, "project_manager")
    kind = "rework_materials" if latest_decision and latest_decision.status == "rework" else "committee_materials"
    due_date = latest_decision.meeting_date or closure.actual_end_date if latest_decision else closure.actual_end_date
    is_overdue = bool(due_date and due_date < date.today() and closure.status != "closed")
    health_label, health_tone = _health_from_due(
        due_date,
        status=closure.status,
        is_overdue=is_overdue,
        default_label="К повторному рассмотрению" if kind == "rework_materials" else "Закрытие в работе",
        default_tone="red" if kind == "rework_materials" else "bank",
    )
    decision_note = ""
    if latest_decision and latest_decision.committee_name:
        decision_note = f" · {latest_decision.committee_name}"

    return _base_item(
        kind=kind,
        title=f"Закрытие проекта · {closure.project.code}",
        primary_url=url_for("closures.detail", closure_id=closure.id),
        primary_label="Карточка закрытия",
        status=closure.status or "draft",
        priority="high" if kind == "rework_materials" else "medium",
        due_date=due_date,
        owner=owner,
        owner_role=owner.role if owner else "project_manager",
        owner_name=owner.full_name if owner else "Руководитель проекта",
        project=closure.project,
        initiative=closure.project.initiative if closure.project else None,
        context=_truncate(
            f"{closure.result_summary or closure.actual_effect or 'Материалы на закрытие проекта.'}{decision_note}",
            140,
        ),
        source_hint=f"Закрытие проекта · {closure.project.code}",
        related={
            "url": url_for("projects.detail", project_id=closure.project_id, tab="documents"),
            "label": "Карточка проекта",
        },
        is_overdue=is_overdue,
        health_label=health_label,
        health_tone=health_tone,
        is_done=closure.status == "closed",
        updated_at=closure.updated_at,
        entity_type="closure",
        entity_id=closure.id,
        has_remarks=bool(latest_decision and latest_decision.status == "rework"),
    )


def _committee_assignment_item(assignment):
    status = assignment_effective_status(assignment)
    is_done = status in {"completed", "removed"}
    health_label, health_tone = _health_from_due(
        assignment.due_date,
        status=status,
        is_overdue=status == "overdue",
        default_label="На исполнении" if not is_done else "Исполнено",
        default_tone="violet" if not is_done else "emerald",
    )

    return _base_item(
        kind="committee_assignment",
        title=assignment.title,
        primary_url=url_for("assignments.detail", assignment_id=assignment.id),
        primary_label="Карточка поручения",
        status=status,
        priority=assignment.priority or "medium",
        due_date=assignment.due_date,
        owner=assignment.assignee,
        owner_role=assignment.assignee.role if assignment.assignee else assignment.assignee_role,
        owner_name=assignment.assignee.full_name if assignment.assignee else "Не назначен",
        project=assignment.project,
        initiative=assignment.initiative or (assignment.project.initiative if assignment.project else None),
        context=_truncate(
            assignment.description
            or assignment.resolution_note
            or "Поручение коллегиального органа требует исполнения.",
            140,
        ),
        source_hint="Поручение коллегиального органа",
        related=_assignment_related(assignment),
        is_overdue=status == "overdue",
        health_label=health_label,
        health_tone=health_tone,
        is_done=is_done,
        updated_at=assignment.updated_at,
        entity_type="committee_assignment",
        entity_id=assignment.id,
        has_remarks=bool(assignment.resolution_note and not is_done),
    )


def _remark_item(remark, *, change_map, closure_map):
    status = remark_effective_status(remark)
    is_done = status in {"resolved", "rejected"}
    is_overdue = status == "overdue"
    owner = remark.assignee
    project = remark.project
    initiative = remark.initiative or (project.initiative if project else None)
    primary_url = _remark_primary_url(remark, change_map=change_map, closure_map=closure_map)
    health_label, health_tone = _health_from_due(
        remark.due_date,
        status=status,
        is_overdue=is_overdue,
        default_label="Требует отработки" if not is_done else "Отработано",
        default_tone="red" if not is_done else "emerald",
    )

    return _base_item(
        kind="remark_resolution",
        title=f"Замечание · {_truncate(remark.text, 80)}",
        primary_url=primary_url,
        primary_label="Открыть контекст",
        status=status,
        priority="high" if is_overdue or status == "new" else "medium",
        due_date=remark.due_date,
        owner=owner,
        owner_role=owner.role if owner else "project_manager",
        owner_name=owner.full_name if owner else "Не назначен",
        project=project,
        initiative=initiative,
        context=_truncate(remark.resolution_comment or remark.text, 140),
        source_hint=f"Замечание · {remark.section_key or 'general'}",
        related=_remark_related(remark, primary_url),
        is_overdue=is_overdue,
        health_label=health_label,
        health_tone=health_tone,
        is_done=is_done,
        updated_at=remark.updated_at,
        entity_type="remark",
        entity_id=remark.id,
        has_remarks=True,
    )


def _decision_item(
    decision,
    *,
    latest_decisions,
    role_user_map,
    project_map,
    initiative_map,
    change_map,
    closure_map,
):
    if decision.status not in DECISION_QUEUE_STATUSES:
        return None

    point = decision.meeting_date or _as_date(decision.created_at)
    if point is None or point < (date.today() - timedelta(days=21)):
        return None

    resolved = _resolve_decision_entity(
        decision,
        project_map=project_map,
        initiative_map=initiative_map,
        change_map=change_map,
        closure_map=closure_map,
    )
    if resolved is None:
        return None

    latest_key = (decision.entity_type, decision.entity_id)
    if latest_decisions.get(latest_key) is not decision:
        return None

    owner = _decision_owner(resolved, role_user_map)
    priority = "high" if decision.status in {"rework", "rejected"} else "medium"
    return _base_item(
        kind="decision_ack",
        title=f"Решение КО · {resolved['title']}",
        primary_url=resolved["primary_url"],
        primary_label="Открыть решение",
        status=decision.status,
        priority=priority,
        due_date=None,
        owner=owner,
        owner_role=owner.role if owner else resolved.get("owner_role"),
        owner_name=owner.full_name if owner else resolved.get("owner_name", "Не назначен"),
        project=resolved.get("project"),
        initiative=resolved.get("initiative"),
        context=_truncate(decision.summary or "Необходимо ознакомиться с зафиксированным решением.", 140),
        source_hint=f"Решение коллегиального органа · {decision.protocol_number or 'без номера'}",
        related=resolved.get("related"),
        is_overdue=False,
        health_label="К ознакомлению",
        health_tone="slate",
        is_done=False,
        updated_at=decision.created_at,
        entity_type="committee_decision",
        entity_id=decision.id,
        has_remarks=decision.status in {"rework", "rejected"},
    )


def _base_item(
    *,
    kind,
    title,
    primary_url,
    primary_label,
    status,
    priority,
    due_date,
    owner,
    owner_role,
    owner_name,
    project,
    initiative,
    context,
    source_hint,
    related,
    is_overdue,
    health_label,
    health_tone,
    is_done,
    updated_at,
    entity_type,
    entity_id,
    has_remarks,
):
    kind_meta = KIND_MAP.get(kind, {"label": kind, "tone": "slate"})
    project = project or getattr(initiative, "project", None)
    return {
        "id": f"{entity_type}-{entity_id}",
        "entity_type": entity_type,
        "entity_id": entity_id,
        "kind": kind,
        "type_label": kind_meta["label"],
        "type_tone": kind_meta["tone"],
        "title": title,
        "primary_url": primary_url,
        "primary_label": primary_label,
        "status": status or "new",
        "priority": priority or "medium",
        "due_date": due_date,
        "due_label": format_date(due_date),
        "owner_id": owner.id if owner else None,
        "owner_name": owner_name or "Не назначен",
        "owner_role": owner_role or "participant",
        "project_id": project.id if project else None,
        "project_code": project.code if project else None,
        "project_name": project.name if project else None,
        "project_url": url_for("projects.detail", project_id=project.id) if project else None,
        "initiative_id": initiative.id if initiative else None,
        "initiative_code": initiative.code if initiative else None,
        "initiative_name": initiative.name if initiative else None,
        "initiative_url": url_for("initiatives.detail", initiative_id=initiative.id) if initiative else None,
        "context": context,
        "source_hint": source_hint,
        "related": related,
        "is_overdue": is_overdue,
        "health_label": health_label,
        "health_tone": health_tone,
        "is_done": is_done,
        "updated_at": updated_at or datetime.utcnow(),
        "watcher_ids": [],
        "has_remarks": has_remarks,
    }


def _classify_task_kind(task):
    text = " ".join(filter(None, [task.title, task.description])).lower()
    if task.status == "review":
        return "validation_check"
    if "контрольн" in text or "checkpoint" in text:
        return "control_point_confirm"
    if "вех" in text or "milestone" in text:
        return "milestone_confirm"
    if "эффект" in text:
        return "effect_confirm"
    return "project_task"


def _classify_approval_kind(project):
    if project and project.closure and project.closure.status in QUEUE_CLOSURE_STATUSES:
        return "approval_closure"
    if project and any(change.status in QUEUE_CHANGE_STATUSES for change in project.change_requests):
        return "approval_change"
    return "approval_opening"


def _approval_links(approval, kind):
    project = approval.project
    if kind == "approval_closure" and project and project.closure:
        return (
            url_for("closures.detail", closure_id=project.closure.id),
            "Карточка закрытия",
            {
                "url": url_for("projects.detail", project_id=project.id, tab="documents"),
                "label": "Карточка проекта",
            },
        )
    if kind == "approval_change" and project:
        active_change = next(
            (
                change
                for change in sorted(
                    project.change_requests,
                    key=lambda row: row.updated_at or row.created_at,
                    reverse=True,
                )
                if change.status in QUEUE_CHANGE_STATUSES
            ),
            None,
        )
        if active_change:
            return (
                url_for("changes.detail", change_id=active_change.id),
                "Карточка изменения",
                {
                    "url": url_for("projects.detail", project_id=project.id, tab="documents"),
                    "label": "Карточка проекта",
                },
            )
    return (
        url_for("projects.output_detail", project_id=approval.project_id),
        "Карточка открытия",
        {
            "url": url_for("projects.detail", project_id=approval.project_id),
            "label": "Карточка проекта",
        },
    )


def _task_related(task):
    if task.parent_task:
        return {
            "url": url_for("tasks.detail", task_id=task.parent_task.id),
            "label": "Родительская задача",
        }
    return None


def _change_context(change, latest_decision):
    parts = []
    if change.description:
        parts.append(_truncate(change.description, 90))
    delta = float((change.new_budget_amount or 0) - (change.old_budget_amount or 0))
    if delta:
        parts.append(f"Бюджет {format_signed_money(delta)}")
    if change.new_end_date and change.old_end_date and change.new_end_date != change.old_end_date:
        parts.append(f"Срок до {format_date(change.new_end_date)}")
    if latest_decision and latest_decision.status == "rework":
        parts.append("Есть замечания коллегиального органа")
    return " · ".join(parts) or "Материалы по изменению проекта."


def _decision_owner(resolved, role_user_map):
    if resolved.get("project") is not None:
        return _pick_user_for_role(role_user_map, "project_manager")
    if resolved.get("initiative") is not None:
        return _pick_user_for_role(role_user_map, "project_office")
    return _pick_user_for_role(role_user_map, "project_office")


def _resolve_decision_entity(decision, *, project_map, initiative_map, change_map, closure_map):
    if decision.entity_type == "initiative":
        initiative = initiative_map.get(decision.entity_id)
        if initiative is None:
            return None
        return {
            "title": f"{initiative.code} · {initiative.name}",
            "primary_url": url_for("initiatives.detail", initiative_id=initiative.id, tab="history"),
            "initiative": initiative,
            "project": initiative.projects[0] if initiative.projects else None,
            "owner_role": "project_office",
            "owner_name": "Проектный офис",
            "related": None,
        }
    if decision.entity_type == "project":
        project = project_map.get(decision.entity_id)
        if project is None:
            return None
        return {
            "title": f"{project.code} · {project.name}",
            "primary_url": url_for("projects.output_detail", project_id=project.id),
            "project": project,
            "initiative": project.initiative,
            "owner_role": "project_manager",
            "owner_name": "Руководитель проекта",
            "related": {
                "url": url_for("projects.detail", project_id=project.id),
                "label": "Карточка проекта",
            },
        }
    if decision.entity_type == "change_request":
        change = change_map.get(decision.entity_id)
        if change is None:
            return None
        return {
            "title": f"{change.code} · {change.title}",
            "primary_url": url_for("changes.detail", change_id=change.id, tab="committee"),
            "project": change.project,
            "initiative": change.project.initiative if change.project else None,
            "owner_role": "project_manager",
            "owner_name": "Руководитель проекта",
            "related": {
                "url": url_for("projects.detail", project_id=change.project_id, tab="documents"),
                "label": "Карточка проекта",
            },
        }
    if decision.entity_type == "closure":
        closure = closure_map.get(decision.entity_id)
        if closure is None:
            return None
        return {
            "title": f"{closure.project.code} · {closure.project.name}",
            "primary_url": url_for("closures.detail", closure_id=closure.id, tab="committee"),
            "project": closure.project,
            "initiative": closure.project.initiative if closure.project else None,
            "owner_role": "project_manager",
            "owner_name": "Руководитель проекта",
            "related": {
                "url": url_for("projects.detail", project_id=closure.project_id, tab="documents"),
                "label": "Карточка проекта",
            },
        }
    return None


def _assignment_related(assignment):
    if assignment.related_output_type == "change_request" and assignment.related_output_id:
        return {
            "url": url_for("changes.detail", change_id=assignment.related_output_id),
            "label": "Карточка изменения",
        }
    if assignment.related_output_type == "closure" and assignment.related_output_id:
        return {
            "url": url_for("closures.detail", closure_id=assignment.related_output_id),
            "label": "Карточка закрытия",
        }
    if assignment.related_output_type == "project_open" and assignment.project_id:
        return {
            "url": url_for("projects.output_detail", project_id=assignment.project_id),
            "label": "Карточка открытия",
        }
    if assignment.related_output_type == "initiative" and assignment.initiative_id:
        return {
            "url": url_for("initiatives.detail", initiative_id=assignment.initiative_id, tab="history"),
            "label": "Карточка инициативы",
        }
    if assignment.project_id:
        return {
            "url": url_for("projects.detail", project_id=assignment.project_id),
            "label": "Карточка проекта",
        }
    return None


def _remark_primary_url(remark, *, change_map, closure_map):
    if remark.related_entity_type == "change_request":
        return url_for("changes.detail", change_id=remark.related_entity_id, tab="remarks")
    if remark.related_entity_type == "closure":
        return url_for("closures.detail", closure_id=remark.related_entity_id, tab="remarks")
    if remark.related_entity_type == "initiative":
        return url_for("initiatives.detail", initiative_id=remark.related_entity_id, tab="remarks")
    if remark.related_entity_type == "project" and remark.project_id:
        if remark.related_output_type in {"opening", "project_open"}:
            return url_for("projects.output_detail", project_id=remark.project_id)
        return url_for("projects.detail", project_id=remark.project_id, tab="remarks")
    if remark.project_id:
        return url_for("projects.detail", project_id=remark.project_id, tab="remarks")
    if remark.initiative_id:
        return url_for("initiatives.detail", initiative_id=remark.initiative_id, tab="remarks")
    return url_for("tasks.index")


def _remark_related(remark, primary_url):
    if remark.output:
        return {"url": primary_url, "label": remark.output.title}
    if remark.document and remark.document.attachment:
        return {
            "url": url_for("main.download_document", document_id=remark.document.attachment.id),
            "label": "Связанный документ",
        }
    return None


def _item_matches(item, selected):
    if selected["q"]:
        needle = selected["q"].lower()
        haystack = " ".join(
            filter(
                None,
                [
                    item["title"],
                    item["type_label"],
                    item["context"],
                    item.get("project_code"),
                    item.get("project_name"),
                    item.get("initiative_code"),
                    item.get("initiative_name"),
                    item.get("owner_name"),
                    item.get("source_hint"),
                ],
            )
        ).lower()
        if needle not in haystack:
            return False

    if selected["status"] != "all" and item["status"] != selected["status"]:
        return False
    if selected["kind"] != "all" and item["kind"] != selected["kind"]:
        return False
    if selected["project_id"] != "all" and str(item.get("project_id") or "") != selected["project_id"]:
        return False
    if selected["initiative_id"] != "all" and str(item.get("initiative_id") or "") != selected["initiative_id"]:
        return False
    if selected["assignee_id"] != "all" and str(item.get("owner_id") or "") != selected["assignee_id"]:
        return False
    if selected["role"] != "all" and item.get("owner_role") != selected["role"]:
        return False
    if selected["priority"] != "all" and item["priority"] != selected["priority"]:
        return False
    if selected["overdue"] == "yes" and not item["is_overdue"]:
        return False
    if selected["overdue"] == "no" and item["is_overdue"]:
        return False
    if not _matches_due_window(item, selected["due_window"]):
        return False
    if not _matches_quick_view(item, selected["quick_view"]):
        return False
    return True


def _matches_due_window(item, due_window):
    if due_window == "all":
        return True
    due_date = item.get("due_date")
    today = date.today()
    if due_window == "today":
        return due_date == today
    if due_window == "tomorrow":
        return due_date == today + timedelta(days=1)
    if due_window == "week":
        return bool(due_date and today <= due_date <= today + timedelta(days=7))
    if due_window == "no_due":
        return due_date is None
    return True


def _matches_quick_view(item, quick_view):
    if quick_view == "all":
        return True
    if quick_view == "overdue":
        return item["is_overdue"]
    if quick_view == "approval":
        return item["kind"].startswith("approval_")
    if quick_view == "assignments":
        return item["kind"] == "committee_assignment"
    if quick_view == "validation":
        return item["kind"] == "validation_check"
    if quick_view == "high_priority":
        return item["priority"] in {"high", "critical"}
    return True


def _sort_key(item):
    return (
        _attention_bucket(item),
        item.get("due_date") or date.max,
        -_priority_weight(item.get("priority")),
        -_datetime_weight(item.get("updated_at")),
        item["title"],
    )


def _attention_bucket(item):
    if item["is_overdue"]:
        return 0
    if _is_due_today(item):
        return 1
    if item["kind"].startswith("approval_") and item["status"] in {"pending", "rework"}:
        return 2
    if _is_due_tomorrow(item):
        return 3
    if item.get("has_remarks"):
        return 4
    if item["priority"] == "critical":
        return 5
    if item["priority"] == "high":
        return 6
    if item["is_done"]:
        return 20
    return 10


def _type_group(items):
    counts = Counter(item["kind"] for item in items)
    rows = []
    for kind in sorted(counts, key=_kind_sort_key):
        meta = KIND_MAP.get(kind, {"label": kind, "tone": "slate"})
        rows.append(
            {
                "label": meta["label"],
                "tone": meta["tone"],
                "count": counts[kind],
            }
        )
    return rows


def _status_group(items):
    counts = Counter(item["status"] for item in items)
    rows = []
    for status in sorted(counts, key=_status_sort_key):
        rows.append(
            {
                "label": STATUS_LABELS.get(status, status),
                "tone": _tone_for_status(status),
                "count": counts[status],
            }
        )
    return rows


def _project_group(items):
    grouped = defaultdict(list)
    for item in items:
        if item.get("project_id"):
            grouped[item["project_id"]].append(item)
    rows = []
    for project_id, project_items in grouped.items():
        sample = project_items[0]
        rows.append(
            {
                "label": sample.get("project_code") or "Без проекта",
                "note": sample.get("project_name") or "Без названия",
                "count": len(project_items),
            }
        )
    rows.sort(key=lambda item: (-item["count"], item["label"]))
    return rows[:8]


def _pick_user_for_role(role_user_map, role):
    if not role:
        return None
    candidates = role_user_map.get(role) or []
    return candidates[0] if candidates else None


def _latest_decision_map(decisions):
    latest = {}
    for decision in decisions:
        key = (decision.entity_type, decision.entity_id)
        point = decision.meeting_date or _as_date(decision.created_at) or date.min
        current = latest.get(key)
        current_point = (
            (current.meeting_date or _as_date(current.created_at) or date.min)
            if current
            else date.min
        )
        if current is None or point >= current_point:
            latest[key] = decision
    return latest


def _health_from_due(due_date, *, status, is_overdue, default_label=None, default_tone=None):
    if is_overdue:
        return ("Просрочено", "red")
    if status in DONE_STATUSES:
        return ("Завершено", "emerald")
    if due_date == date.today():
        return ("Сегодня", "amber")
    if due_date == date.today() + timedelta(days=1):
        return ("Завтра", "amber")
    if due_date and due_date <= date.today() + timedelta(days=7):
        return ("Ближайший срок", "sky")
    if due_date is None:
        if default_label and default_tone:
            return (default_label, default_tone)
        return ("Без срока", "slate")
    if default_label and default_tone:
        return (default_label, default_tone)
    return ("В норме", "emerald")


def _is_due_today(item):
    return item.get("due_date") == date.today()


def _is_due_tomorrow(item):
    return item.get("due_date") == date.today() + timedelta(days=1)


def _status_sort_key(status):
    try:
        return QUEUE_STATUS_ORDER.index(status)
    except ValueError:
        return len(QUEUE_STATUS_ORDER) + 1


def _kind_sort_key(kind):
    try:
        return [item[0] for item in KIND_DEFINITIONS].index(kind)
    except ValueError:
        return len(KIND_DEFINITIONS) + 1


def _priority_weight(priority):
    weights = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    return weights.get(priority or "medium", 0)


def _datetime_weight(value):
    value = value or datetime.min
    return value.toordinal() * 86400 + value.hour * 3600 + value.minute * 60 + value.second


def _as_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    return value


def _kpi(title, value, note, tone):
    return {"title": title, "value": value, "note": note, "tone": tone}


def _tone_for_status(status):
    return {
        "approved": "emerald",
        "implemented": "emerald",
        "done": "emerald",
        "completed": "emerald",
        "closed": "slate",
        "new": "slate",
        "todo": "slate",
        "pending": "amber",
        "review": "sky",
        "in_review": "sky",
        "in_progress": "bank",
        "draft": "slate",
        "rework": "red",
        "rejected": "red",
        "overdue": "red",
        "removed": "slate",
    }.get(status, "bank")


def _truncate(value, limit=140):
    if not value:
        return ""
    clean = " ".join(str(value).split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def format_date(value):
    if not value:
        return "—"
    return value.strftime("%d.%m.%Y")


def format_signed_money(value):
    amount = round(float(value or 0), 2)
    sign = "+" if amount > 0 else ""
    if amount == int(amount):
        return f"{sign}{int(amount):,}".replace(",", " ") + " ₽"
    return f"{sign}{amount:,.2f}".replace(",", " ").replace(".", ",") + " ₽"
