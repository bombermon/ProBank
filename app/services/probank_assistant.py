from __future__ import annotations

import json
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from ..lookups import (
    APPROVAL_TYPE_LABELS,
    DECISION_TYPE_LABELS,
    OUTPUT_TYPE_LABELS,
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
    ProjectRisk,
    ProjectVersion,
    Remark,
    Task,
)
from ..utils import log_audit, normalize_output_type, remark_effective_status
from . import get_ai_agent
from .analytics import build_analytics_dashboard
from .committee_assignments import assignment_effective_status

ASSISTANT_NOTICE = (
    "Результат сформирован как черновик. Перед использованием его нужно проверить и подтвердить вручную."
)
MAX_RESPONSE_LENGTH = 14000

ACTION_TITLES = {
    "initiative_summary": "Сводка по инициативе",
    "project_summary": "Сводка по проекту",
    "output_summary": "Сводка по выходу",
    "structure_remarks": "Структурировать замечания",
    "compare_versions": "Сравнить версии",
    "draft_assignments": "Подготовить поручения",
    "explain_analytics": "Объяснить аналитику",
}

SUPPORTED_CONTEXT_ACTIONS = {
    "initiative": {"initiative_summary", "structure_remarks"},
    "project": {"project_summary", "structure_remarks", "compare_versions"},
    "project_output": {"output_summary", "draft_assignments", "structure_remarks"},
    "change_request": {"output_summary", "compare_versions", "draft_assignments", "structure_remarks"},
    "closure": {"output_summary", "draft_assignments", "structure_remarks"},
    "analytics": {"explain_analytics"},
}


def run_assistant_action(
    *,
    context_type: str,
    context_id: int | None,
    action_key: str,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    context_type = (context_type or "").strip()
    action_key = (action_key or "").strip()
    allowed_actions = SUPPORTED_CONTEXT_ACTIONS.get(context_type)
    if not allowed_actions:
        raise ValueError("Неизвестный контекст ассистента.")
    if action_key not in allowed_actions:
        raise ValueError("Сценарий недоступен для выбранного контекста.")

    context = _load_context(context_type, context_id, filters or {})
    scenario = _build_scenario(context, action_key)

    agent = get_ai_agent()
    meta = agent.meta()
    result_text = scenario["fallback_markdown"]
    used_llm = False

    if scenario["has_enough_data"] and meta.available:
        prompt = _build_llm_prompt(
            action_title=ACTION_TITLES[action_key],
            context_title=context["title"],
            instruction=scenario["llm_instruction"],
            snapshot=scenario["snapshot"],
        )
        llm_text = _sanitize_response(agent.run_markdown_task(action_key, prompt))
        if _is_usable_llm_text(llm_text):
            result_text = llm_text
            used_llm = True

    result_text = _sanitize_response(result_text)
    if not result_text:
        result_text = _insufficient_markdown("Ассистент не смог подготовить черновик по текущему контексту.")

    _log_invocation(
        context=context,
        action_key=action_key,
        used_llm=used_llm,
        provider=meta.provider,
        model=meta.model,
        has_enough_data=scenario["has_enough_data"],
    )

    return {
        "context_title": context["title"],
        "action_title": ACTION_TITLES[action_key],
        "action_key": action_key,
        "text": result_text,
        "notice": ASSISTANT_NOTICE,
        "used_llm": used_llm,
        "meta": {
            "provider": meta.provider,
            "model": meta.model,
            "available": meta.available,
            "message": meta.message,
        },
    }


def _load_remarks(
    entity_type: str,
    entity_id: int,
    *,
    project_id: int | None = None,
    initiative_id: int | None = None,
    output_type: str | None = None,
    output_id: int | None = None,
) -> list[Remark]:
    clauses = [
        (Remark.related_entity_type == entity_type) & (Remark.related_entity_id == entity_id)
    ]
    if project_id:
        clauses.append(Remark.project_id == project_id)
    if initiative_id:
        clauses.append(Remark.initiative_id == initiative_id)
    if output_type and output_id:
        clauses.append(
            (Remark.related_output_type == normalize_output_type(output_type))
            & (Remark.related_output_id == output_id)
        )
    return (
        Remark.query.options(selectinload(Remark.author), selectinload(Remark.assignee))
        .filter(or_(*clauses))
        .order_by(Remark.updated_at.desc(), Remark.id.desc())
        .all()
    )


def _load_context(context_type: str, context_id: int | None, filters: dict[str, Any]) -> dict[str, Any]:
    if context_type == "initiative":
        if not context_id:
            raise ValueError("Не указан идентификатор инициативы.")
        initiative = (
            Initiative.query.options(selectinload(Initiative.projects))
            .filter_by(id=int(context_id))
            .first_or_404()
        )
        decisions = (
            CommitteeDecision.query.filter_by(entity_type="initiative", entity_id=initiative.id)
            .order_by(CommitteeDecision.created_at.desc())
            .all()
        )
        return {
            "type": context_type,
            "id": initiative.id,
            "title": f"Инициатива {initiative.code}",
            "entity_label": initiative.name,
            "log_entity_type": "initiative",
            "log_entity_id": initiative.id,
            "initiative": initiative,
            "project": initiative.projects[0] if initiative.projects else None,
            "decisions": decisions,
            "remarks": _load_remarks(
                "initiative",
                initiative.id,
                initiative_id=initiative.id,
                output_type="initiative",
                output_id=initiative.id,
            ),
        }

    if context_type == "project":
        if not context_id:
            raise ValueError("Не указан идентификатор проекта.")
        project = (
            Project.query.options(
                selectinload(Project.initiative),
                selectinload(Project.tasks).selectinload(Task.assignee),
                selectinload(Project.approvals),
                selectinload(Project.risks),
                selectinload(Project.versions),
                selectinload(Project.change_requests),
                selectinload(Project.closure),
                selectinload(Project.effect_metrics),
                selectinload(Project.budget_lines),
                selectinload(Project.committee_assignments).selectinload(CommitteeAssignment.assignee),
            )
            .filter_by(id=int(context_id))
            .first_or_404()
        )
        decisions = (
            CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
            .order_by(CommitteeDecision.created_at.desc())
            .all()
        )
        return {
            "type": context_type,
            "id": project.id,
            "title": f"Проект {project.code}",
            "entity_label": project.name,
            "log_entity_type": "project",
            "log_entity_id": project.id,
            "project": project,
            "decisions": decisions,
            "remarks": _load_remarks(
                "project",
                project.id,
                project_id=project.id,
                initiative_id=project.initiative_id,
            ),
        }

    if context_type == "project_output":
        if not context_id:
            raise ValueError("Не указан идентификатор проекта.")
        project = (
            Project.query.options(
                selectinload(Project.initiative),
                selectinload(Project.approvals),
                selectinload(Project.risks),
                selectinload(Project.change_requests),
                selectinload(Project.committee_assignments).selectinload(CommitteeAssignment.assignee),
            )
            .filter_by(id=int(context_id))
            .first_or_404()
        )
        decisions = (
            CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
            .order_by(CommitteeDecision.created_at.desc())
            .all()
        )
        output_decisions = [item for item in decisions if item.decision_type == "project_open"] or decisions
        attachments = (
            DocumentAttachment.query.filter_by(entity_type="project", entity_id=project.id)
            .order_by(DocumentAttachment.uploaded_at.desc())
            .all()
        )
        output_assignments = (
            CommitteeAssignment.query.options(selectinload(CommitteeAssignment.assignee))
            .filter_by(related_output_type="project_open", related_output_id=project.id)
            .order_by(CommitteeAssignment.sort_order.asc(), CommitteeAssignment.id.asc())
            .all()
        )
        return {
            "type": context_type,
            "id": project.id,
            "title": f"Выход на открытие проекта {project.code}",
            "entity_label": project.name,
            "log_entity_type": "project",
            "log_entity_id": project.id,
            "project": project,
            "output_kind": "project_open",
            "output_title": OUTPUT_TYPE_LABELS.get("project_open", "Открытие проекта"),
            "decisions": output_decisions,
            "project_decisions": decisions,
            "attachments": attachments,
            "assignments": output_assignments,
            "remarks": _load_remarks(
                "project",
                project.id,
                project_id=project.id,
                initiative_id=project.initiative_id,
                output_type="opening",
                output_id=project.id,
            ),
        }

    if context_type == "change_request":
        if not context_id:
            raise ValueError("Не указан идентификатор изменения.")
        change = (
            ChangeRequest.query.options(
                selectinload(ChangeRequest.project).selectinload(Project.initiative),
                selectinload(ChangeRequest.project).selectinload(Project.approvals),
                selectinload(ChangeRequest.project).selectinload(Project.versions),
                selectinload(ChangeRequest.project).selectinload(Project.risks),
                selectinload(ChangeRequest.project).selectinload(Project.committee_assignments),
                selectinload(ChangeRequest.versions),
            )
            .filter_by(id=int(context_id))
            .first_or_404()
        )
        decisions = (
            CommitteeDecision.query.filter_by(entity_type="change_request", entity_id=change.id)
            .order_by(CommitteeDecision.created_at.desc())
            .all()
        )
        attachments = (
            DocumentAttachment.query.filter_by(entity_type="change_request", entity_id=change.id)
            .order_by(DocumentAttachment.uploaded_at.desc())
            .all()
        )
        assignments = (
            CommitteeAssignment.query.options(selectinload(CommitteeAssignment.assignee))
            .filter_by(related_output_type="change_request", related_output_id=change.id)
            .order_by(CommitteeAssignment.sort_order.asc(), CommitteeAssignment.id.asc())
            .all()
        )
        return {
            "type": context_type,
            "id": change.id,
            "title": f"Изменение {change.code}",
            "entity_label": change.title,
            "log_entity_type": "change_request",
            "log_entity_id": change.id,
            "change_request": change,
            "project": change.project,
            "output_kind": "change_request",
            "output_title": OUTPUT_TYPE_LABELS.get("change_request", "Изменение"),
            "decisions": decisions,
            "attachments": attachments,
            "assignments": assignments,
            "remarks": _load_remarks(
                "change_request",
                change.id,
                project_id=change.project_id,
                initiative_id=change.project.initiative_id if change.project else None,
                output_type="change",
                output_id=change.id,
            ),
        }

    if context_type == "closure":
        if not context_id:
            raise ValueError("Не указан идентификатор закрытия.")
        closure = (
            ProjectClosure.query.options(
                selectinload(ProjectClosure.project).selectinload(Project.initiative),
                selectinload(ProjectClosure.project).selectinload(Project.approvals),
                selectinload(ProjectClosure.project).selectinload(Project.risks),
                selectinload(ProjectClosure.project).selectinload(Project.effect_metrics),
            )
            .filter_by(id=int(context_id))
            .first_or_404()
        )
        decisions = (
            CommitteeDecision.query.filter_by(entity_type="closure", entity_id=closure.id)
            .order_by(CommitteeDecision.created_at.desc())
            .all()
        )
        attachments = (
            DocumentAttachment.query.filter_by(entity_type="closure", entity_id=closure.id)
            .order_by(DocumentAttachment.uploaded_at.desc())
            .all()
        )
        assignments = (
            CommitteeAssignment.query.options(selectinload(CommitteeAssignment.assignee))
            .filter_by(related_output_type="closure", related_output_id=closure.id)
            .order_by(CommitteeAssignment.sort_order.asc(), CommitteeAssignment.id.asc())
            .all()
        )
        return {
            "type": context_type,
            "id": closure.id,
            "title": f"Закрытие проекта {closure.project.code}",
            "entity_label": closure.project.name,
            "log_entity_type": "closure",
            "log_entity_id": closure.id,
            "closure": closure,
            "project": closure.project,
            "output_kind": "closure",
            "output_title": OUTPUT_TYPE_LABELS.get("closure", "Закрытие проекта"),
            "decisions": decisions,
            "attachments": attachments,
            "assignments": assignments,
            "remarks": _load_remarks(
                "closure",
                closure.id,
                project_id=closure.project_id,
                initiative_id=closure.project.initiative_id if closure.project else None,
                output_type="closure",
                output_id=closure.id,
            ),
        }

    if context_type == "analytics":
        dashboard = build_analytics_dashboard(filters)
        return {
            "type": context_type,
            "id": None,
            "title": "Аналитика проектного портфеля",
            "entity_label": "Аналитика",
            "log_entity_type": "assistant",
            "log_entity_id": 0,
            "dashboard": dashboard,
            "filters": filters,
        }

    raise ValueError("Контекст ассистента не поддерживается.")


def _build_scenario(context: dict[str, Any], action_key: str) -> dict[str, Any]:
    if action_key == "initiative_summary":
        return _initiative_summary(context)
    if action_key == "project_summary":
        return _project_summary(context)
    if action_key == "output_summary":
        return _output_summary(context)
    if action_key == "structure_remarks":
        return _structure_remarks(context)
    if action_key == "compare_versions":
        return _compare_versions(context)
    if action_key == "draft_assignments":
        return _draft_assignments(context)
    if action_key == "explain_analytics":
        return _explain_analytics(context)
    raise ValueError("Неизвестный сценарий ассистента.")


def _initiative_summary(context: dict[str, Any]) -> dict[str, Any]:
    initiative = context["initiative"]
    project = context.get("project")
    decisions = context.get("decisions", [])

    risks = []
    if project is not None:
        risks = [risk.title for risk in project.risks if risk.status != "closed"][:4]

    problem_points = []
    if not initiative.description:
        problem_points.append("в карточке инициативы не заполнено описание")
    if not initiative.expected_effect:
        problem_points.append("не зафиксирован ожидаемый эффект")
    if not initiative.target_end_date:
        problem_points.append("не указан плановый срок завершения")
    if project is None and initiative.status != "approved":
        problem_points.append("инициатива еще не перешла в проектный контур")
    if project is not None and project.status in {"internal_review", "office_review", "committee_review"}:
        problem_points.append("связанный проект все еще находится в согласовании")

    key_params = {
        "Код": initiative.code,
        "Статус": STATUS_LABELS.get(initiative.status, initiative.status),
        "Приоритет": PRIORITY_LABELS.get(initiative.priority, initiative.priority),
        "Период": f"{_fmt_date(initiative.target_start_date)} - {_fmt_date(initiative.target_end_date)}",
        "Бизнес-владелец": initiative.business_owner or "не указан",
        "Спонсор": initiative.sponsor_name or "не указан",
        "Переход в проект": project.code if project is not None else "пока не открыт",
    }

    fallback = "\n".join(
        [
            "## Краткое описание",
            _paragraph(initiative.description or "Карточка инициативы содержит только базовые атрибуты и требует управленческой детализации."),
            "",
            "## Ключевые параметры",
            _bullet_map(key_params),
            "",
            "## Бюджет и ожидаемый эффект",
            _bullet_lines(
                [
                    f"Ожидаемый бюджет: {_fmt_money(initiative.expected_budget, initiative.currency)}.",
                    f"Ожидаемый эффект: {initiative.expected_effect or 'в карточке не зафиксирован.'}",
                ]
            ),
            "",
            "## Риски",
            _bullet_lines(risks or ["Явные риски в карточке инициативы не выделены; нужен отдельный управленческий комментарий."]),
            "",
            "## Статус и проблемные места",
            _bullet_lines(
                [f"Текущий статус: {STATUS_LABELS.get(initiative.status, initiative.status)}."]
                + (problem_points or ["Критичных пробелов по базовым полям не выявлено."])
            ),
            "",
            "## Контур решений",
            _bullet_lines(
                [
                    _decision_line(item)
                    for item in decisions[:3]
                ]
                or ["Решения коллегиального органа по инициативе пока не зафиксированы."]
            ),
        ]
    )

    snapshot = {
        "initiative": {
            "code": initiative.code,
            "name": initiative.name,
            "status": STATUS_LABELS.get(initiative.status, initiative.status),
            "priority": PRIORITY_LABELS.get(initiative.priority, initiative.priority),
            "description": initiative.description or "",
            "budget": _fmt_money(initiative.expected_budget, initiative.currency),
            "effect": initiative.expected_effect or "",
            "period": key_params["Период"],
            "business_owner": key_params["Бизнес-владелец"],
            "sponsor": key_params["Спонсор"],
        },
        "linked_project": {
            "code": project.code,
            "status": STATUS_LABELS.get(project.status, project.status),
        } if project is not None else None,
        "risks": risks,
        "problem_points": problem_points,
        "decisions": [_decision_snapshot(item) for item in decisions[:5]],
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Сформируй компактную управленческую сводку по инициативе. "
            "Обязательно отрази краткое описание, ключевые параметры, бюджет, эффект, риски, статус и проблемные места. "
            "Не придумывай отсутствующие факты."
        ),
        "snapshot": snapshot,
    }


def _project_summary(context: dict[str, Any]) -> dict[str, Any]:
    project = context["project"]
    tasks = list(project.tasks)
    approvals = list(project.approvals)
    risks = list(project.risks)
    changes = list(project.change_requests)

    overdue_tasks = [task for task in tasks if _is_task_overdue(task)]
    active_changes = [item for item in changes if item.status in {"draft", "review", "approved"}]
    active_approvals = [item for item in approvals if item.status in {"pending", "in_review", "rework"}]
    critical_risks = [item for item in risks if item.impact == "high" and item.status != "closed"]
    completed_tasks = [task for task in tasks if task.status == "done"]

    deviations = []
    if overdue_tasks:
        deviations.append(f"есть просроченные задачи: {len(overdue_tasks)}")
    if active_changes:
        deviations.append(f"идут изменения по проекту: {len(active_changes)}")
    if active_approvals:
        deviations.append(f"не завершены внутренние согласования: {len(active_approvals)}")
    if project.end_date and project.end_date < date.today() and project.status not in {"closed", "closing"}:
        deviations.append("плановый срок проекта уже наступил, а проект не закрыт")

    attention = []
    for task in sorted(overdue_tasks, key=lambda item: (item.due_date or date.max, item.key))[:4]:
        attention.append(
            f"{task.key}: {task.title} (срок {_fmt_date(task.due_date)}, статус {STATUS_LABELS.get(task.status, task.status)})"
        )
    for approval in active_approvals[:3]:
        label = APPROVAL_TYPE_LABELS.get(approval.approval_type, approval.approval_type)
        note = f"{label}: {STATUS_LABELS.get(approval.status, approval.status)}"
        if approval.comment:
            note += f" - {approval.comment}"
        attention.append(note)

    fallback = "\n".join(
        [
            "## Управленческая сводка",
            _paragraph(project.description or "Карточка проекта содержит базовые атрибуты, но часть управленческих пояснений еще не детализирована."),
            "",
            "## Текущее состояние",
            _bullet_lines(
                [
                    f"Статус проекта: {STATUS_LABELS.get(project.status, project.status)}.",
                    f"Период: {_fmt_date(project.start_date)} - {_fmt_date(project.end_date)}.",
                    f"Бюджет: {_fmt_money(project.budget_amount, project.currency)}.",
                    f"Выполнено задач: {len(completed_tasks)} из {len(tasks)}.",
                ]
            ),
            "",
            "## Отклонения",
            _bullet_lines(deviations or ["Явных отклонений по ключевым признакам не выявлено."]),
            "",
            "## Зоны внимания",
            _bullet_lines(attention or ["На текущем срезе нет задач и согласований, требующих немедленного вмешательства."]),
            "",
            "## Риски",
            _bullet_lines(
                [
                    f"{risk.title} ({STATUS_LABELS.get(risk.status, risk.status)})"
                    for risk in critical_risks[:4]
                ]
                or [
                    f"{risk.title} ({STATUS_LABELS.get(risk.status, risk.status)})"
                    for risk in risks[:4]
                ]
                or ["Риски по проекту пока не заведены."]
            ),
            "",
            "## Статус проекта",
            _bullet_lines(
                [
                    f"Текущий статус в системе: {STATUS_LABELS.get(project.status, project.status)}.",
                    f"Активных запросов на изменение: {len(active_changes)}.",
                    f"Открытых рисков: {len([item for item in risks if item.status != 'closed'])}.",
                ]
            ),
        ]
    )

    snapshot = {
        "project": {
            "code": project.code,
            "name": project.name,
            "status": STATUS_LABELS.get(project.status, project.status),
            "description": project.description or "",
            "period": f"{_fmt_date(project.start_date)} - {_fmt_date(project.end_date)}",
            "budget": _fmt_money(project.budget_amount, project.currency),
            "expected_effect": project.expected_effect or "",
            "risk_summary": project.risk_summary or "",
        },
        "task_summary": {
            "total": len(tasks),
            "done": len(completed_tasks),
            "overdue": len(overdue_tasks),
            "attention": attention[:6],
        },
        "approvals": [
            {
                "type": APPROVAL_TYPE_LABELS.get(item.approval_type, item.approval_type),
                "status": STATUS_LABELS.get(item.status, item.status),
                "comment": item.comment or "",
            }
            for item in approvals
        ],
        "changes": [
            {
                "code": item.code,
                "status": STATUS_LABELS.get(item.status, item.status),
                "budget_delta": _fmt_money((item.new_budget_amount or 0) - (item.old_budget_amount or 0), project.currency),
            }
            for item in active_changes[:4]
        ],
        "risks": [
            {
                "title": item.title,
                "status": STATUS_LABELS.get(item.status, item.status),
                "impact": item.impact,
            }
            for item in risks[:6]
        ],
        "deviations": deviations,
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Подготовь краткую управленческую сводку по проекту. "
            "Нужно показать текущее состояние, отклонения, задачи и согласования, требующие внимания, риски и итоговый статус проекта. "
            "Не выдумывай факты сверх переданного среза."
        ),
        "snapshot": snapshot,
    }


def _output_summary(context: dict[str, Any]) -> dict[str, Any]:
    output_kind = context["output_kind"]
    project = context["project"]
    decisions = context.get("decisions", [])
    attachments = context.get("attachments", [])
    assignments = context.get("assignments", [])
    remarks = context.get("remarks", [])
    active_remarks = [
        item for item in remarks if remark_effective_status(item) not in {"resolved", "rejected"}
    ]

    if output_kind == "project_open":
        materials = [
            project.description or "описание проекта не заполнено",
            project.expected_effect or "ожидаемый эффект не зафиксирован",
            project.risk_summary or "сводка по рискам не заполнена",
        ]
        important_changes = [
            "выход связан с открытием проекта и фиксацией базовых параметров",
            f"в системе зафиксирован статус проекта: {STATUS_LABELS.get(project.status, project.status)}",
        ]
        attention = []
        active_approvals = [item for item in project.approvals if item.status in {"pending", "in_review", "rework"}]
        if active_approvals:
            attention.extend(
                f"{APPROVAL_TYPE_LABELS.get(item.approval_type, item.approval_type)}: {STATUS_LABELS.get(item.status, item.status)}"
                for item in active_approvals
            )
        if not attachments:
            attention.append("к выходу пока не загружены файлы")
        if active_remarks:
            attention.append(f"есть активные замечания по выходу: {len(active_remarks)}")
    elif output_kind == "change_request":
        change = context["change_request"]
        materials = [
            change.description or "описание изменения не заполнено",
            f"бюджет: {_fmt_money(change.old_budget_amount, project.currency)} -> {_fmt_money(change.new_budget_amount, project.currency)}",
            f"срок: {_fmt_date(change.old_start_date)} - {_fmt_date(change.old_end_date)} -> {_fmt_date(change.new_start_date)} - {_fmt_date(change.new_end_date)}",
        ]
        important_changes = _version_change_lines(
            old_budget=change.old_budget_amount,
            new_budget=change.new_budget_amount,
            old_start=change.old_start_date,
            new_start=change.new_start_date,
            old_end=change.old_end_date,
            new_end=change.new_end_date,
            old_effect=change.old_effect,
            new_effect=change.new_effect,
            old_risks=change.old_risk_summary,
            new_risks=change.new_risk_summary,
        )
        attention = []
        if change.status in {"draft", "review"}:
            attention.append(f"изменение еще не утверждено: {STATUS_LABELS.get(change.status, change.status)}")
        if decisions and decisions[0].status == "rework":
            attention.append("последнее решение комитета требует доработки материалов")
        if not attachments:
            attention.append("по изменению пока не приложены материалы")
        if active_remarks:
            attention.append(f"есть активные замечания по изменению: {len(active_remarks)}")
    else:
        closure = context["closure"]
        materials = [
            closure.result_summary or "итоговый результат не заполнен",
            closure.lessons_learned or "lessons learned не заполнены",
            f"фактический бюджет: {_fmt_money(closure.actual_budget_amount, project.currency)}",
        ]
        important_changes = _closure_change_lines(project, closure)
        attention = []
        if closure.status != "closed":
            attention.append(f"закрытие проекта еще не завершено: {STATUS_LABELS.get(closure.status, closure.status)}")
        if not attachments:
            attention.append("по закрытию пока не приложены итоговые файлы")
        if active_remarks:
            attention.append(f"есть активные замечания по закрытию: {len(active_remarks)}")

    fallback = "\n".join(
        [
            "## Резюме материалов",
            _bullet_lines(materials),
            "",
            "## Ключевые решения",
            _bullet_lines([_decision_line(item) for item in decisions[:4]] or ["Решения по данному выходу пока не зафиксированы."]),
            "",
            "## Ключевые поручения",
            _bullet_lines([_assignment_line(item) for item in assignments[:5]] or ["Поручения по данному выходу пока не сформированы."]),
            "",
            "## Замечания",
            _bullet_lines([_remark_line(item) for item in remarks[:5]] or ["Замечания по данному выходу пока не заведены."]),
            "",
            "## Важные изменения",
            _bullet_lines(important_changes or ["Существенные изменения в карточке выхода не выделены."]),
            "",
            "## Что требует внимания",
            _bullet_lines(attention or ["Критичных пробелов по текущему выходу не обнаружено."]),
        ]
    )

    snapshot = {
        "output_type": OUTPUT_TYPE_LABELS.get(output_kind, output_kind),
        "project": {
            "code": project.code,
            "name": project.name,
            "status": STATUS_LABELS.get(project.status, project.status),
        },
        "materials": materials,
        "decisions": [_decision_snapshot(item) for item in decisions[:5]],
        "assignments": [_assignment_snapshot(item) for item in assignments[:6]],
        "remarks": [_remark_snapshot(item) for item in remarks[:6]],
        "important_changes": important_changes,
        "attention": attention,
        "attachments_count": len(attachments),
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Сформируй краткую сводку по выходу на коллегиальный орган. "
            "Нужно отразить резюме материалов, ключевые решения, ключевые поручения, важные изменения и то, что требует внимания. "
            "Не выходи за пределы предоставленного контекста."
        ),
        "snapshot": snapshot,
    }


def _structure_remarks(context: dict[str, Any]) -> dict[str, Any]:
    project = context.get("project")
    initiative = context.get("initiative") or (project.initiative if project else None)
    approvals = list(project.approvals) if project else []
    decisions = context.get("decisions", [])

    remarks = []
    for remark in context.get("remarks", []):
        remarks.append(
            {
                "source": _remark_source_label(remark),
                "status": STATUS_LABELS.get(remark_effective_status(remark), remark_effective_status(remark)),
                "text": remark.text,
                "section": remark.section_key or "general",
                "assignee": remark.assignee.full_name if remark.assignee else "не назначен",
                "due_date": remark.due_date.isoformat() if remark.due_date else "",
                "resolution": remark.resolution_comment or "",
            }
        )

    # Совместимый fallback оставлен только для старых баз без новой сущности Remark.
    for approval in approvals:
        if approval.comment:
            remarks.append(
                {
                    "source": APPROVAL_TYPE_LABELS.get(approval.approval_type, approval.approval_type),
                    "status": STATUS_LABELS.get(approval.status, approval.status),
                    "text": approval.comment,
                    "section": approval.approval_type,
                    "assignee": "руководитель проекта",
                    "due_date": "",
                    "resolution": "",
                }
            )
    for decision in decisions[:3]:
        if decision.summary and decision.status in {"rework", "rejected"}:
            remarks.append(
                {
                    "source": decision.committee_name or "Коллегиальный орган",
                    "status": STATUS_LABELS.get(decision.status, decision.status),
                    "text": decision.summary,
                    "section": "committee",
                    "assignee": "проектный офис",
                    "due_date": decision.meeting_date.isoformat() if decision.meeting_date else "",
                    "resolution": "",
                }
            )

    if not remarks:
        return {
            "has_enough_data": False,
            "fallback_markdown": _insufficient_markdown(
                "В выбранном контексте нет текстовых замечаний, которые можно структурировать."
            ),
            "llm_instruction": "",
            "snapshot": {},
        }

    grouped = _group_remarks(remarks)
    response_drafts = _remark_response_drafts(remarks)
    fallback = "\n".join(
        [
            "## Источники замечаний",
            _bullet_lines(
                [
                    f"{item['source']} ({item['status']}): {item['text']}"
                    for item in remarks
                ]
            ),
            "",
            "## Краткая сводка",
            _bullet_lines(
                [
                    f"Всего замечаний: {len(remarks)}.",
                    f"Открытые или требующие внимания: {sum(1 for item in remarks if item['status'] not in {'Отработано', 'Отклонено', 'Утвержден'})}.",
                    "Основной фокус: финансы, ресурсы, документы и замечания коллегиального органа.",
                ]
            ),
            "",
            "## Темы",
            _bullet_lines(
                [
                    f"{title}: {', '.join(values)}"
                    for title, values in grouped["themes"].items()
                ]
                or ["Замечания не удалось разложить по темам автоматически."]
            ),
            "",
            "## Дубли и пересечения",
            _bullet_lines(grouped["duplicates"] or ["Явных дублей по формулировкам не найдено."]),
            "",
            "## Список доработок",
            _bullet_lines(grouped["improvements"] or ["Нужна ручная детализация списка доработок."]),
            "",
            "## Черновики ответа / отработки",
            _bullet_lines(response_drafts),
        ]
    )

    snapshot = {
        "context": context.get("title"),
        "project": {
            "code": project.code,
            "name": project.name,
            "status": STATUS_LABELS.get(project.status, project.status),
        } if project else None,
        "initiative": {
            "code": initiative.code,
            "name": initiative.name,
            "status": STATUS_LABELS.get(initiative.status, initiative.status),
        } if initiative else None,
        "remarks": remarks,
        "themes": grouped["themes"],
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Структурируй замечания по банковскому проектному контексту. "
            "Нужно сгруппировать замечания, убрать дубли, выделить темы, подготовить краткую сводку "
            "и предложить черновики ответа или отработки. "
            "Не придумывай замечания, которых нет в исходном списке."
        ),
        "snapshot": snapshot,
    }


def _compare_versions(context: dict[str, Any]) -> dict[str, Any]:
    if context["type"] == "project":
        project = context["project"]
        versions = sorted(project.versions, key=lambda item: item.version_number or 0)
        if len(versions) >= 2:
            previous = versions[-2]
            current = versions[-1]
            comparison = _compare_version_payloads(
                current_label=f"Версия {current.version_number}",
                previous_label=f"Версия {previous.version_number}",
                old_budget=previous.budget_amount,
                new_budget=current.budget_amount,
                old_start=previous.start_date,
                new_start=current.start_date,
                old_end=previous.end_date,
                new_end=current.end_date,
                old_effect=previous.expected_effect,
                new_effect=current.expected_effect,
                old_risks=previous.risk_summary,
                new_risks=current.risk_summary,
                old_scope=previous.scope_summary,
                new_scope=current.scope_summary,
            )
        else:
            active_change = next(
                (item for item in project.change_requests if item.status in {"draft", "review", "approved"}),
                None,
            )
            if active_change is None:
                return {
                    "has_enough_data": False,
                    "fallback_markdown": _insufficient_markdown(
                        "Для проекта нет двух сохраненных версий и нет активного запроса на изменение, поэтому сравнение выполнить нельзя."
                    ),
                    "llm_instruction": "",
                    "snapshot": {},
                }
            comparison = _compare_version_payloads(
                current_label=f"Изменение {active_change.code}",
                previous_label="Текущая версия проекта",
                old_budget=active_change.old_budget_amount,
                new_budget=active_change.new_budget_amount,
                old_start=active_change.old_start_date,
                new_start=active_change.new_start_date,
                old_end=active_change.old_end_date,
                new_end=active_change.new_end_date,
                old_effect=active_change.old_effect,
                new_effect=active_change.new_effect,
                old_risks=active_change.old_risk_summary,
                new_risks=active_change.new_risk_summary,
                old_scope=active_change.old_scope_summary,
                new_scope=active_change.new_scope_summary,
            )
        project_for_currency = project
    else:
        change = context["change_request"]
        comparison = _compare_version_payloads(
            current_label=f"Изменение {change.code}",
            previous_label="Предыдущая версия проекта",
            old_budget=change.old_budget_amount,
            new_budget=change.new_budget_amount,
            old_start=change.old_start_date,
            new_start=change.new_start_date,
            old_end=change.old_end_date,
            new_end=change.new_end_date,
            old_effect=change.old_effect,
            new_effect=change.new_effect,
            old_risks=change.old_risk_summary,
            new_risks=change.new_risk_summary,
            old_scope=change.old_scope_summary,
            new_scope=change.new_scope_summary,
        )
        project_for_currency = change.project

    fallback = "\n".join(
        [
            f"## Сравнение: {comparison['previous_label']} -> {comparison['current_label']}",
            "",
            "## Что изменилось",
            _bullet_lines(comparison["changed_lines"] or ["Существенных изменений по ключевым параметрам не обнаружено."]),
            "",
            "## Бюджет, сроки, эффект и риски",
            _bullet_lines(comparison["focused_lines"] or ["Изменения по ключевым параметрам не выявлены."]),
            "",
            "## Может потребоваться повторное согласование",
            _bullet_lines(comparison["approval_lines"] or ["Формальных оснований для повторного согласования не выявлено."]),
        ]
    )

    snapshot = {
        "previous_label": comparison["previous_label"],
        "current_label": comparison["current_label"],
        "changed_lines": comparison["changed_lines"],
        "focused_lines": comparison["focused_lines"],
        "approval_lines": comparison["approval_lines"],
        "currency": project_for_currency.currency if project_for_currency is not None else "RUB",
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Сравни текущую и предыдущую версию проекта. "
            "Нужно показать, что изменилось, отдельно выделить сроки, бюджет, эффект и риски, "
            "а также отметить, что может потребовать повторного согласования."
        ),
        "snapshot": snapshot,
    }


def _draft_assignments(context: dict[str, Any]) -> dict[str, Any]:
    project = context["project"]
    decisions = context.get("decisions", [])
    decision = decisions[0] if decisions else None
    assignments = context.get("assignments", [])
    output_kind = context["output_kind"]

    role_hints = []
    for item in assignments:
        if item.assignee_role:
            role_hints.append(item.assignee_role)
        elif item.assignee is not None:
            role_hints.append(item.assignee.role)
    role_hints = list(dict.fromkeys(role_hints))[:4]

    if output_kind == "project_open":
        drafts = [
            ("Актуализировать паспорт проекта с учетом решения", "project_manager", 5),
            ("Подготовить пакет подтверждающих материалов по бюджету и эффекту", "finance", 7),
            ("Согласовать контрольные точки первого релиза", "project_office", 10),
            ("Подтвердить план работ и ответственных по запуску", "business", 12),
        ]
    elif output_kind == "change_request":
        drafts = [
            ("Уточнить и перепроверить экономический эффект изменения", "finance", 5),
            ("Доработать материалы по срокам и рискам изменения", "project_manager", 7),
            ("Подготовить обновленный пакет на повторное рассмотрение", "project_office", 9),
            ("Согласовать план внедрения после утверждения изменения", "it_manager", 12),
        ]
    else:
        drafts = [
            ("Подтвердить фактический эффект и итоговые показатели проекта", "business", 5),
            ("Закрыть замечания по итоговому отчету и lessons learned", "project_manager", 7),
            ("Передать результаты проекта в операционный контур", "project_office", 10),
            ("Подготовить архив материалов и подтверждение закрытия", "administrator", 12),
        ]

    due_base = decision.meeting_date if decision and decision.meeting_date else date.today()
    prepared = [
        {
            "title": title,
            "role": ROLE_LABELS.get(role, role),
            "due": _fmt_date(due_base + timedelta(days=offset)),
        }
        for title, role, offset in drafts
    ]

    fallback = "\n".join(
        [
            "## Черновик поручений",
            _bullet_lines(
                [
                    f"{item['title']} - рекомендуемый тип ответственного: {item['role']}; ориентир по сроку: {item['due']}."
                    for item in prepared
                ]
            ),
            "",
            "## Основание",
            _bullet_lines(
                [
                    decision.summary if decision and decision.summary else "Решение по данному выходу не детализировано в карточке.",
                    f"Контекст выхода: {OUTPUT_TYPE_LABELS.get(output_kind, output_kind)} по проекту {project.code}.",
                    "Черновик не сохранен автоматически и требует ручного подтверждения пользователем.",
                ]
            ),
        ]
    )

    snapshot = {
        "project": {"code": project.code, "name": project.name},
        "output_type": OUTPUT_TYPE_LABELS.get(output_kind, output_kind),
        "decision": _decision_snapshot(decision) if decision else None,
        "existing_roles": [ROLE_LABELS.get(item, item) for item in role_hints],
        "draft_assignments": prepared,
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Подготовь черновик поручений коллегиального органа по текущему выходу. "
            "Нужно предложить краткие формулировки, при возможности указать ориентир по сроку и тип ответственного. "
            "Ничего не сохраняй и не делай вид, что поручения уже утверждены."
        ),
        "snapshot": snapshot,
    }


def _explain_analytics(context: dict[str, Any]) -> dict[str, Any]:
    dashboard = context["dashboard"]
    kpis = {item["title"]: item["value"] for item in dashboard["kpis"]}

    problem_projects = _collect_section_titles(dashboard["sections"], "Проекты на изменении")
    overdue_items = _collect_section_titles(dashboard["sections"], "Просроченные задачи")
    critical_risks = _collect_section_titles(dashboard["sections"], "Критичные риски")
    opening_items = _collect_section_titles(dashboard["sections"], "Проекты на открытии")

    attention = []
    if kpis.get("Просроченные задачи", 0):
        attention.append(f"просроченные задачи: {kpis['Просроченные задачи']}")
    if kpis.get("Критичные риски", 0):
        attention.append(f"критичные риски: {kpis['Критичные риски']}")
    if kpis.get("Проекты на открытии", 0):
        attention.append(f"проекты на открытии: {kpis['Проекты на открытии']}")
    if kpis.get("Открытые запросы на изменение", 0):
        attention.append(f"активные изменения: {kpis['Открытые запросы на изменение']}")

    fallback = "\n".join(
        [
            "## Управленческий комментарий",
            _paragraph(
                "Аналитический экран показывает состояние портфеля по инициативам, проектам, изменениям, рискам, задачам и поручениям. "
                "Основной фокус внимания следует держать на проблемных задачах, критичных рисках и проектах, которые задерживаются в согласовании."
            ),
            "",
            "## Какие показатели требуют внимания",
            _bullet_lines(attention or ["На текущем фильтре не выделены показатели с явным отклонением."]),
            "",
            "## Проблемные проекты",
            _bullet_lines(problem_projects or opening_items or ["Проблемные проекты по текущему фильтру не выделены."]),
            "",
            "## Просрочки и риски",
            _bullet_lines(overdue_items + critical_risks or ["Явных просрочек и критичных рисков по текущему срезу не найдено."]),
        ]
    )

    snapshot = {
        "summary": dashboard["summary"],
        "kpis": dashboard["kpis"],
        "problem_projects": problem_projects,
        "overdue_items": overdue_items,
        "critical_risks": critical_risks,
        "opening_projects": opening_items,
    }

    return {
        "has_enough_data": True,
        "fallback_markdown": fallback,
        "llm_instruction": (
            "Подготовь краткий управленческий комментарий по аналитике. "
            "Объясни, какие показатели требуют внимания, выдели проблемные проекты, просрочки и риски. "
            "Не придумывай цифры вне переданного среза."
        ),
        "snapshot": snapshot,
    }


def _build_llm_prompt(*, action_title: str, context_title: str, instruction: str, snapshot: dict[str, Any]) -> str:
    return (
        "Ты - внутренний ассистент ProBank в банковской системе управления проектами.\n"
        "Правила:\n"
        "- не принимай решений за пользователя;\n"
        "- не утверждай, что что-то уже согласовано, если этого нет в контексте;\n"
        "- не придумывай факты и числа;\n"
        "- если данных мало, прямо напиши об этом;\n"
        "- отвечай на русском языке;\n"
        "- верни только markdown без HTML;\n"
        "- результат должен быть пригоден как черновик для управленческой работы.\n\n"
        f"Сценарий: {action_title}\n"
        f"Контекст: {context_title}\n"
        f"Задача: {instruction}\n\n"
        "Данные:\n"
        f"{json.dumps(snapshot, ensure_ascii=False, indent=2)}\n"
    )


def _compare_version_payloads(
    *,
    current_label: str,
    previous_label: str,
    old_budget: Decimal | int | float | None,
    new_budget: Decimal | int | float | None,
    old_start: date | None,
    new_start: date | None,
    old_end: date | None,
    new_end: date | None,
    old_effect: str | None,
    new_effect: str | None,
    old_risks: str | None,
    new_risks: str | None,
    old_scope: str | None = None,
    new_scope: str | None = None,
) -> dict[str, Any]:
    changed_lines = []
    focused_lines = []
    approval_lines = []

    old_budget_value = float(old_budget or 0)
    new_budget_value = float(new_budget or 0)
    if round(old_budget_value, 2) != round(new_budget_value, 2):
        delta = new_budget_value - old_budget_value
        changed_lines.append(
            f"Бюджет изменился: {_fmt_money(old_budget_value, 'RUB')} -> {_fmt_money(new_budget_value, 'RUB')} ({_fmt_signed_money(delta)})."
        )
        focused_lines.append("Есть изменение бюджета проекта.")
        approval_lines.append("Изменение бюджета может потребовать повторного согласования финансового блока.")

    if old_start != new_start or old_end != new_end:
        changed_lines.append(
            f"Сроки изменились: {_fmt_date(old_start)} - {_fmt_date(old_end)} -> {_fmt_date(new_start)} - {_fmt_date(new_end)}."
        )
        if old_end and new_end:
            shift = (new_end - old_end).days
            focused_lines.append(f"Срок завершения смещен на {shift:+d} дн.")
        else:
            focused_lines.append("Плановые даты проекта были изменены.")
        approval_lines.append("Изменение сроков может потребовать повторного согласования у проектного офиса и бизнеса.")

    if _normalize_text(old_effect) != _normalize_text(new_effect):
        changed_lines.append("Изменен блок ожидаемого эффекта.")
        focused_lines.append("Изменился ожидаемый эффект проекта.")
        approval_lines.append("Изменение эффекта желательно повторно проверить с бизнес-заказчиком.")

    if _normalize_text(old_risks) != _normalize_text(new_risks):
        changed_lines.append("Изменена сводка по рискам.")
        focused_lines.append("Изменился риск-профиль проекта.")
        approval_lines.append("Изменение рисков стоит повторно рассмотреть на согласовании.")

    if old_scope is not None or new_scope is not None:
        if _normalize_text(old_scope) != _normalize_text(new_scope):
            changed_lines.append("Изменен состав работ / периметр проекта.")
            approval_lines.append("Изменение периметра проекта может требовать повторного согласования проектного решения.")

    if not approval_lines and changed_lines:
        approval_lines.append("Существенные изменения есть, но формальные основания для повторного согласования нужно подтвердить вручную.")

    return {
        "current_label": current_label,
        "previous_label": previous_label,
        "changed_lines": changed_lines,
        "focused_lines": focused_lines,
        "approval_lines": list(dict.fromkeys(approval_lines)),
    }


def _version_change_lines(
    *,
    old_budget: Decimal | int | float | None,
    new_budget: Decimal | int | float | None,
    old_start: date | None,
    new_start: date | None,
    old_end: date | None,
    new_end: date | None,
    old_effect: str | None,
    new_effect: str | None,
    old_risks: str | None,
    new_risks: str | None,
) -> list[str]:
    comparison = _compare_version_payloads(
        current_label="Новая версия",
        previous_label="Предыдущая версия",
        old_budget=old_budget,
        new_budget=new_budget,
        old_start=old_start,
        new_start=new_start,
        old_end=old_end,
        new_end=new_end,
        old_effect=old_effect,
        new_effect=new_effect,
        old_risks=old_risks,
        new_risks=new_risks,
    )
    return comparison["changed_lines"]


def _closure_change_lines(project: Project, closure: ProjectClosure) -> list[str]:
    lines = []
    if float(project.budget_amount or 0) != float(closure.actual_budget_amount or 0):
        delta = float((closure.actual_budget_amount or 0) - (project.budget_amount or 0))
        lines.append(
            f"Факт бюджета отличается от плана: {_fmt_money(project.budget_amount, project.currency)} -> {_fmt_money(closure.actual_budget_amount, project.currency)} ({_fmt_signed_money(delta)})."
        )
    if project.end_date != closure.actual_end_date:
        lines.append(
            f"Факт срока отличается от плана: {_fmt_date(project.end_date)} -> {_fmt_date(closure.actual_end_date)}."
        )
    if _normalize_text(project.expected_effect) != _normalize_text(closure.actual_effect):
        lines.append("Фактический эффект отличается от планового описания.")
    return lines


def _remark_source_label(remark: Remark) -> str:
    section = remark.section_key or "general"
    if remark.output:
        return f"{remark.output.title} · {section}"
    if remark.project:
        return f"Проект {remark.project.code} · {section}"
    if remark.initiative:
        return f"Инициатива {remark.initiative.code} · {section}"
    return section


def _remark_response_drafts(remarks: list[dict[str, str]]) -> list[str]:
    drafts = []
    for item in remarks[:6]:
        assignee = item.get("assignee") or "ответственный не назначен"
        due_date = item.get("due_date") or "срок требует уточнения"
        text = _truncate_plain(item["text"], 140)
        drafts.append(
            f"{item['source']}: принять в работу, закрепить за {assignee}, срок {due_date}; "
            f"черновик ответа: материалы будут актуализированы с учетом замечания «{text}»."
        )
    return drafts or ["Для подготовки ответа нужно выбрать замечания и назначить ответственных."]


def _group_remarks(remarks: list[dict[str, str]]) -> dict[str, Any]:
    themes = {
        "Бюджет и экономика": [],
        "Сроки и этапность": [],
        "Документы и материалы": [],
        "Риски и контроль": [],
        "Интеграции и архитектура": [],
        "Эффект и бизнес-требования": [],
        "Прочее": [],
    }
    duplicates = []
    seen = {}

    keyword_map = {
        "Бюджет и экономика": ("бюдж", "capex", "opex", "лимит", "эконом", "стоим"),
        "Сроки и этапность": ("срок", "этап", "дорож", "release", "релиз", "этапн"),
        "Документы и материалы": ("паспорт", "пакет", "материал", "маршрут", "схем"),
        "Риски и контроль": ("риск", "sla", "контрол", "монитор", "провер"),
        "Интеграции и архитектура": ("интеграц", "архитект", "сервис", "шлюз"),
        "Эффект и бизнес-требования": ("эффект", "ценност", "бизнес", "kpi", "метрик"),
    }

    for remark in remarks:
        text = remark["text"].strip()
        normalized = _normalize_text(text)
        if normalized in seen:
            duplicates.append(f"{remark['source']}: дублирует замечание '{seen[normalized]}'")
            continue
        seen[normalized] = text

        title = "Прочее"
        lowered = normalized
        for theme_name, keywords in keyword_map.items():
            if any(keyword in lowered for keyword in keywords):
                title = theme_name
                break
        themes[title].append(text)

    improvements = []
    if themes["Бюджет и экономика"]:
        improvements.append("Уточнить бюджетную модель, лимиты и этапность затрат.")
    if themes["Сроки и этапность"]:
        improvements.append("Пересобрать дорожную карту и контрольные сроки по этапам.")
    if themes["Документы и материалы"]:
        improvements.append("Доработать паспорт проекта, маршрутную схему и пакет материалов.")
    if themes["Риски и контроль"]:
        improvements.append("Уточнить контрольные меры, риск-сценарии и мониторинг исполнения.")
    if themes["Интеграции и архитектура"]:
        improvements.append("Подтвердить архитектурную схему и состав интеграций.")
    if themes["Эффект и бизнес-требования"]:
        improvements.append("Перепроверить бизнес-эффект, KPI и полноту требований.")

    compact_themes = {
        title: values
        for title, values in themes.items()
        if values
    }
    return {
        "themes": compact_themes,
        "duplicates": duplicates,
        "improvements": improvements,
    }


def _log_invocation(
    *,
    context: dict[str, Any],
    action_key: str,
    used_llm: bool,
    provider: str,
    model: str | None,
    has_enough_data: bool,
) -> None:
    details = (
        f"Контекст: {context['type']}; сценарий: {action_key}; "
        f"LLM: {'yes' if used_llm else 'no'}; provider: {provider}; "
        f"model: {model or 'n/a'}; enough_data: {'yes' if has_enough_data else 'no'}."
    )
    log_audit(
        context["log_entity_type"],
        context["log_entity_id"],
        "assistant_run",
        details=details,
        actor="assistant",
    )


def _sanitize_response(value: str | None) -> str:
    if not value:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    text = text.strip()
    if len(text) > MAX_RESPONSE_LENGTH:
        text = text[:MAX_RESPONSE_LENGTH].rstrip() + "\n\n_Ответ сокращен по длине._"
    return text


def _is_usable_llm_text(value: str) -> bool:
    if not value:
        return False
    lowered = value.lower()
    bad_prefixes = (
        "ollama ",
        "сеть:",
        "ошибка http",
        "агент в режиме заглушки",
    )
    if lowered.startswith(bad_prefixes):
        return False
    return True


def _collect_section_titles(sections: list[dict[str, Any]], title: str) -> list[str]:
    for section in sections:
        if section.get("title") == title:
            return [item.get("title") for item in section.get("items", []) if item.get("title")]
    return []


def _is_task_overdue(task: Task) -> bool:
    return bool(task.due_date and task.due_date < date.today() and task.status != "done")


def _decision_line(item: CommitteeDecision) -> str:
    label = item.committee_name or DECISION_TYPE_LABELS.get(item.decision_type, "Коллегиальный орган")
    parts = [label]
    if item.meeting_date:
        parts.append(_fmt_date(item.meeting_date))
    parts.append(STATUS_LABELS.get(item.status, item.status))
    line = " - ".join(parts)
    if item.summary:
        line += f": {item.summary}"
    return line


def _assignment_line(item: CommitteeAssignment) -> str:
    role = item.assignee.full_name if item.assignee is not None else ROLE_LABELS.get(item.assignee_role, item.assignee_role or "не назначен")
    return (
        f"{item.title} (ответственный: {role}; "
        f"срок: {_fmt_date(item.due_date)}; "
        f"статус: {STATUS_LABELS.get(assignment_effective_status(item), assignment_effective_status(item))})"
    )


def _remark_line(item: Remark) -> str:
    status = remark_effective_status(item)
    assignee = item.assignee.full_name if item.assignee else "не назначен"
    return (
        f"{item.section_key or 'general'}: {item.text} "
        f"(ответственный: {assignee}; срок: {_fmt_date(item.due_date)}; "
        f"статус: {STATUS_LABELS.get(status, status)})"
    )


def _decision_snapshot(item: CommitteeDecision | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "committee_name": item.committee_name or "",
        "status": STATUS_LABELS.get(item.status, item.status),
        "meeting_date": _fmt_date(item.meeting_date),
        "summary": item.summary or "",
        "protocol_number": item.protocol_number or "",
    }


def _assignment_snapshot(item: CommitteeAssignment) -> dict[str, Any]:
    role = item.assignee.full_name if item.assignee is not None else ROLE_LABELS.get(item.assignee_role, item.assignee_role or "не назначен")
    return {
        "title": item.title,
        "role": role,
        "due_date": _fmt_date(item.due_date),
        "status": STATUS_LABELS.get(assignment_effective_status(item), assignment_effective_status(item)),
    }


def _remark_snapshot(item: Remark) -> dict[str, Any]:
    status = remark_effective_status(item)
    return {
        "section": item.section_key or "general",
        "text": item.text,
        "assignee": item.assignee.full_name if item.assignee else "",
        "due_date": _fmt_date(item.due_date),
        "status": STATUS_LABELS.get(status, status),
        "resolution_comment": item.resolution_comment or "",
    }


def _fmt_date(value: date | None) -> str:
    if not value:
        return "не указано"
    return value.strftime("%d.%m.%Y")


def _fmt_money(value: Decimal | int | float | None, currency: str) -> str:
    amount = float(value or 0)
    if amount == int(amount):
        rendered = f"{int(amount):,}".replace(",", " ")
    else:
        rendered = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    return f"{rendered} {currency}"


def _fmt_signed_money(value: Decimal | int | float | None) -> str:
    amount = float(value or 0)
    sign = "+" if amount > 0 else ""
    if amount == int(amount):
        rendered = f"{sign}{int(amount):,}".replace(",", " ")
    else:
        rendered = f"{sign}{amount:,.2f}".replace(",", " ").replace(".", ",")
    return f"{rendered} RUB"


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).lower().split())


def _paragraph(value: str) -> str:
    return " ".join(str(value).split())


def _truncate_plain(value: str, limit: int = 140) -> str:
    text = _paragraph(value)
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def _bullet_lines(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines)


def _bullet_map(values: dict[str, Any]) -> str:
    return "\n".join(f"- {key}: {value}" for key, value in values.items())


def _insufficient_markdown(message: str) -> str:
    return "\n".join(
        [
            "## Недостаточно данных",
            _paragraph(message),
            "",
            "Ассистент не генерирует выводы из воздуха и ждет, когда в карточке появятся нужные сведения.",
        ]
    )
