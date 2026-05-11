from __future__ import annotations

import struct
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from textwrap import shorten

from flask import current_app
from sqlalchemy import or_

from ..lookups import (
    DOCUMENT_STATUS_LABELS,
    DOCUMENT_TYPE_LABELS,
    OUTPUT_TYPE_LABELS,
    PRIORITY_LABELS,
    ROLE_LABELS,
    STATUS_LABELS,
)
from ..models import (
    AuditLog,
    ChangeRequest,
    CommitteeAssignment,
    CommitteeDecision,
    DocumentRecord,
    ManagementOutput,
    Project,
    ProjectClosure,
    ProjectVersion,
    Remark,
    Task,
    User,
)
from ..services.committee_assignments import assignment_effective_status
from ..utils import remark_effective_status


def build_project_passport_context(project: Project, version_id: int | None = None) -> dict:
    versions = sorted(project.versions, key=lambda item: item.version_number or 0)
    version = _select_version(project, versions, version_id)
    snapshot = _snapshot(project, version)
    decisions = _project_decisions(project)
    assignments = (
        CommitteeAssignment.query.filter_by(project_id=project.id)
        .order_by(CommitteeAssignment.due_date.is_(None), CommitteeAssignment.due_date, CommitteeAssignment.id)
        .all()
    )
    outputs = (
        ManagementOutput.query.filter(
            or_(
                ManagementOutput.project_id == project.id,
                (ManagementOutput.related_entity_type == "project")
                & (ManagementOutput.related_entity_id == project.id),
            )
        )
        .order_by(ManagementOutput.created_at.asc(), ManagementOutput.id.asc())
        .all()
    )
    documents = (
        DocumentRecord.query.filter(
            or_(
                DocumentRecord.project_id == project.id,
                (DocumentRecord.related_entity_type == "project")
                & (DocumentRecord.related_entity_id == project.id),
            )
        )
        .order_by(DocumentRecord.created_at.asc(), DocumentRecord.id.asc())
        .all()
    )
    remarks = (
        Remark.query.filter(
            or_(
                Remark.project_id == project.id,
                (Remark.related_entity_type == "project") & (Remark.related_entity_id == project.id),
            )
        )
        .order_by(Remark.updated_at.desc(), Remark.id.desc())
        .all()
    )
    audit_entries = (
        AuditLog.query.filter_by(entity_type="project", entity_id=project.id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(12)
        .all()
    )

    return {
        "generated_at": datetime.now(),
        "document_title": "Паспорт проекта",
        "system_name": "ProBank",
        "project": project,
        "initiative": project.initiative,
        "snapshot": snapshot,
        "version": _version_block(version, versions),
        "roles": _roles(project),
        "participants": _participants(project, assignments),
        "approvals": _approvals(project),
        "systems": _scope_section(
            "ИС в периметре проекта",
            project.scope_summary,
            documents,
            ("resource_plan", "effect_calculation", "other"),
        ),
        "infrastructure": _scope_section(
            "ИТ-инфраструктура",
            project.risk_summary,
            documents,
            ("resource_plan", "other"),
        ),
        "procurement": _procurement_section(project, documents),
        "tasks": _tasks(project.tasks),
        "resources": _resources(project.tasks),
        "risks": _risks(project),
        "finance": _finance(project),
        "outputs": _outputs(outputs, documents, remarks),
        "documents": _documents(documents),
        "decisions": _decisions(decisions, project),
        "assignments": _assignments(assignments),
        "remarks": _remarks(remarks),
        "history": _history(versions, audit_entries),
    }


def render_project_passport_pdf(passport: dict) -> bytes:
    doc = _PdfDocument(
        title=f"{passport['project'].code} - паспорт проекта",
        subtitle="Автоматически сформировано из данных ProBank",
    )
    _render_title(doc, passport)
    _render_section(doc, "1. Основные сведения", passport["snapshot"]["rows"])
    _render_section(doc, "2. Роли участников", passport["roles"], columns=["Роль", "Сотрудник / значение", "Источник"])
    _render_section(doc, "3. Ключевые участники", passport["participants"], columns=["Сотрудник", "Роль", "Контекст"])
    _render_section(doc, "4. ИС в периметре проекта", passport["systems"], columns=["Блок", "Сведения"])
    _render_section(doc, "5. ИТ-инфраструктура", passport["infrastructure"], columns=["Блок", "Сведения"])
    _render_section(doc, "6. Закупки", passport["procurement"], columns=["Блок", "Сведения"])
    _render_section(doc, "7. Календарный план", passport["tasks"], columns=["Ключ", "Задача", "Ответственный", "Срок", "Статус"])
    _render_section(doc, "8. Ресурсы", passport["resources"], columns=["Год", "Роль / команда", "Трудозатраты", "Оценка затрат"])
    _render_section(doc, "9. Риски", passport["risks"], columns=["Риск", "Критичность", "Статус", "Меры реагирования"])
    _render_section(doc, "10. Финансы и эффект", passport["finance"], columns=["Показатель", "Значение", "Комментарий"])
    _render_section(doc, "11. Документы и выходы", passport["outputs"], columns=["Выход", "Тип", "Статус", "Документы"])
    _render_section(doc, "12. Документы", passport["documents"], columns=["Документ", "Тип", "Версия", "Статус"])
    _render_section(doc, "13. Решения коллегиального органа", passport["decisions"], columns=["Контекст", "Коллегиальный орган", "Дата", "Решение"])
    _render_section(doc, "14. Поручения коллегиального органа", passport["assignments"], columns=["Поручение", "Ответственный", "Срок", "Статус"])
    _render_section(doc, "15. Замечания", passport["remarks"], columns=["Раздел", "Замечание", "Ответственный", "Статус"])
    _render_section(doc, "16. История изменений", passport["history"], columns=["Дата", "Событие", "Детали"])
    return doc.build()


def _render_title(doc: "_PdfDocument", passport: dict) -> None:
    project = passport["project"]
    snapshot = passport["snapshot"]
    version = passport["version"]
    doc.cover(
        eyebrow="ProBank",
        title="Паспорт проекта",
        subtitle=f"{project.code} · {project.name}",
        meta=[
            ("Дата формирования", _fmt_datetime(passport["generated_at"])),
            ("Версия / редакция", version["label"]),
            ("Статус", snapshot["status"]),
            ("Подразделение", project.department or "не указано"),
        ],
    )


def _render_section(doc: "_PdfDocument", title: str, rows: list, columns: list[str] | None = None) -> None:
    doc.section(title)
    if not rows:
        doc.paragraph("Данные по разделу отсутствуют или пока не ведутся в текущей модели.")
        return
    if columns:
        doc.table(columns, rows)
    else:
        doc.key_values(rows)


def _select_version(project: Project, versions: list[ProjectVersion], version_id: int | None) -> ProjectVersion | None:
    if version_id:
        return next((item for item in versions if item.id == version_id and item.project_id == project.id), None)
    return versions[-1] if versions else None


def _snapshot(project: Project, version: ProjectVersion | None) -> dict:
    budget = version.budget_amount if version else project.budget_amount
    start_date = version.start_date if version else project.start_date
    end_date = version.end_date if version else project.end_date
    expected_effect = version.expected_effect if version else project.expected_effect
    risk_summary = version.risk_summary if version else project.risk_summary
    scope_summary = version.scope_summary if version else project.scope_summary
    status = STATUS_LABELS.get(project.status, project.status)
    rows = [
        ("Код проекта", project.code),
        ("Наименование", project.name),
        ("Статус / стадия", status),
        ("Инициатива-основание", f"{project.initiative.code} · {project.initiative.name}" if project.initiative else "не указана"),
        ("Подразделение", project.department or "не указано"),
        ("ЦФО", project.cost_center or "не указано"),
        ("Период", f"{_fmt_date(start_date)} - {_fmt_date(end_date)}"),
        ("Стоимость проекта", _fmt_money(budget, project.currency)),
        ("Описание", project.description or "описание не заполнено"),
        ("Цели / состав работ", scope_summary or "состав работ не заполнен"),
        ("Ожидаемый эффект", expected_effect or "ожидаемый эффект не заполнен"),
        ("Риск-профиль", risk_summary or "сводка по рискам не заполнена"),
        ("Основание открытия", _opening_basis(project)),
    ]
    return {
        "status": status,
        "budget": budget,
        "start_date": start_date,
        "end_date": end_date,
        "expected_effect": expected_effect,
        "risk_summary": risk_summary,
        "scope_summary": scope_summary,
        "rows": rows,
    }


def _version_block(version: ProjectVersion | None, versions: list[ProjectVersion]) -> dict:
    if version is None:
        return {"label": "Текущая карточка без отдельной версии", "created_at": None}
    return {
        "label": f"Версия {version.version_number} · {version.version_type or 'редакция'}",
        "created_at": version.created_at,
        "available": [
            {
                "id": item.id,
                "label": f"Версия {item.version_number} · {item.version_type or 'редакция'}",
                "created_at": item.created_at,
            }
            for item in versions
        ],
    }


def _roles(project: Project) -> list[list[str]]:
    users_by_role = {
        role: User.query.filter_by(role=role).order_by(User.id).first()
        for role in ("project_manager", "it_manager", "finance", "business", "project_office")
    }
    task_users = {task.assignee.role: task.assignee for task in project.tasks if task.assignee}
    return [
        ["Руководитель проекта", _user_name(task_users.get("project_manager") or users_by_role.get("project_manager")), "задачи проекта / роль"],
        ["ИТ-менеджер", _user_name(task_users.get("it_manager") or users_by_role.get("it_manager")), "задачи проекта / роль"],
        ["Бизнес-владелец", project.initiative.business_owner if project.initiative and project.initiative.business_owner else _user_name(users_by_role.get("business")), "инициатива / роль"],
        ["Финансовый куратор", _user_name(task_users.get("finance") or users_by_role.get("finance")), "задачи проекта / роль"],
        ["Проектный офис", _user_name(task_users.get("project_office") or users_by_role.get("project_office")), "задачи проекта / роль"],
    ]


def _participants(project: Project, assignments: list[CommitteeAssignment]) -> list[list[str]]:
    seen = {}
    for task in project.tasks:
        if task.assignee:
            seen[task.assignee.email] = [task.assignee.full_name, ROLE_LABELS.get(task.assignee.role, task.assignee.role), f"Задачи проекта: {project.code}"]
    for assignment in assignments:
        if assignment.assignee:
            seen[assignment.assignee.email] = [
                assignment.assignee.full_name,
                ROLE_LABELS.get(assignment.assignee.role, assignment.assignee.role),
                "Поручения коллегиального органа",
            ]
    return list(seen.values())[:12]


def _approvals(project: Project) -> list[list[str]]:
    return [
        [
            approval.approval_type,
            approval.reviewer_name or "не указан",
            STATUS_LABELS.get(approval.status, approval.status),
        ]
        for approval in project.approvals
    ]


def _scope_section(title: str, source_text: str | None, documents: list[DocumentRecord], document_types: tuple[str, ...]) -> list[list[str]]:
    rows = []
    if source_text:
        rows.append(["Сведения из карточки", source_text])
    related_documents = [item for item in documents if item.document_type in document_types]
    if related_documents:
        rows.append(["Документы", "; ".join(item.title for item in related_documents[:5])])
    if not rows:
        rows.append([title, "Отдельная модель раздела пока не ведется; сведения могут быть отражены в описании проекта и приложенных документах."])
    return rows


def _procurement_section(project: Project, documents: list[DocumentRecord]) -> list[list[str]]:
    procurement_documents = [
        item for item in documents if item.document_type in {"budget_material", "resource_plan", "other"}
    ]
    rows = []
    if project.budget_lines:
        rows.append(["Бюджетные статьи", "; ".join(f"{line.category}: {_fmt_money(line.amount, project.currency)}" for line in project.budget_lines[:5])])
    if procurement_documents:
        rows.append(["Связанные документы", "; ".join(item.title for item in procurement_documents[:5])])
    if not rows:
        rows.append(["Закупочный контур", "Отдельная модель закупок пока не ведется; финансовые сведения отражены в бюджете и документах проекта."])
    return rows


def _tasks(tasks: list[Task]) -> list[list[str]]:
    rows = []
    for task in sorted(tasks, key=lambda item: (item.due_date or date.max, item.id))[:24]:
        overdue = task.due_date and task.due_date < date.today() and task.status != "done"
        status = STATUS_LABELS.get(task.status, task.status)
        if overdue:
            status = f"{status}; просрочено"
        rows.append([
            task.key,
            task.title,
            task.assignee.full_name if task.assignee else "не назначен",
            _fmt_date(task.due_date),
            status,
        ])
    return rows


def _resources(tasks: list[Task]) -> list[list[str]]:
    grouped = defaultdict(lambda: {"workdays": 0, "cost": 0.0})
    for task in tasks:
        year = (task.due_date or task.start_date or date.today()).year
        role = task.assignee.role if task.assignee else "participant"
        key = (year, ROLE_LABELS.get(role, role))
        grouped[key]["workdays"] += int(task.story_points_workdays() or 0)
        grouped[key]["cost"] += float(task.estimated_cost or 0)
    rows = []
    for (year, role), values in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        rows.append([str(year), role, f"{values['workdays']} чел.-дн.", _fmt_money(values["cost"], "RUB")])
    if not rows:
        rows.append([str(date.today().year), "Проектная команда", "Нет задач с оценкой", "Нет оценки затрат"])
    return rows


def _risks(project: Project) -> list[list[str]]:
    return [
        [
            risk.title,
            f"P:{risk.probability} / I:{risk.impact}",
            STATUS_LABELS.get(risk.status, risk.status),
            risk.mitigation_plan or risk.description or "меры не указаны",
        ]
        for risk in project.risks
    ]


def _finance(project: Project) -> list[list[str]]:
    rows = [
        ["Стоимость проекта", _fmt_money(project.budget_amount, project.currency), "поле карточки проекта"],
        ["Сумма бюджетных статей", _fmt_money(project.total_budget_lines(), project.currency), "агрегат `budget_lines`"],
    ]
    for line in project.budget_lines[:8]:
        rows.append([line.category, _fmt_money(line.amount, project.currency), line.description or ""])
    if project.expected_effect:
        rows.append(["Ожидаемый эффект", project.expected_effect, "карточка проекта"])
    for metric in project.effect_metrics[:8]:
        value = f"база {metric.baseline_value or '-'}; план {metric.target_value or '-'}; факт {metric.actual_value or '-'} {metric.unit or ''}".strip()
        rows.append([metric.metric_name, value, "effect_metrics"])
    return rows


def _outputs(outputs: list[ManagementOutput], documents: list[DocumentRecord], remarks: list[Remark]) -> list[list[str]]:
    rows = []
    for output in outputs:
        docs_count = len([item for item in documents if item.output_id == output.id])
        active_remarks = len([
            item for item in remarks if item.output_id == output.id and remark_effective_status(item) not in {"resolved", "rejected"}
        ])
        rows.append([
            output.title,
            OUTPUT_TYPE_LABELS.get(output.output_type, output.output_type),
            STATUS_LABELS.get(output.status, output.status),
            f"{docs_count} док.; {active_remarks} активн. замеч.",
        ])
    return rows


def _documents(documents: list[DocumentRecord]) -> list[list[str]]:
    return [
        [
            document.title,
            DOCUMENT_TYPE_LABELS.get(document.document_type, document.document_type),
            document.version or "v1",
            DOCUMENT_STATUS_LABELS.get(document.status, STATUS_LABELS.get(document.status, document.status)),
        ]
        for document in documents[:24]
    ]


def _project_decisions(project: Project) -> list[CommitteeDecision]:
    clauses = [
        (CommitteeDecision.entity_type == "project") & (CommitteeDecision.entity_id == project.id)
    ]
    change_ids = [item.id for item in project.change_requests]
    if change_ids:
        clauses.append(
            (CommitteeDecision.entity_type == "change_request")
            & CommitteeDecision.entity_id.in_(change_ids)
        )
    if project.closure:
        clauses.append(
            (CommitteeDecision.entity_type == "closure")
            & (CommitteeDecision.entity_id == project.closure.id)
        )
    return (
        CommitteeDecision.query.filter(or_(*clauses))
        .order_by(CommitteeDecision.meeting_date.desc().nullslast(), CommitteeDecision.created_at.desc())
        .all()
    )


def _decisions(decisions: list[CommitteeDecision], project: Project) -> list[list[str]]:
    rows = []
    for decision in decisions:
        rows.append([
            _decision_context(decision, project),
            decision.committee_name or "Коллегиальный орган",
            _fmt_date(decision.meeting_date),
            f"{STATUS_LABELS.get(decision.status, decision.status)} · {decision.protocol_number or 'без протокола'} · {shorten(decision.summary or '', width=180, placeholder='...')}",
        ])
    return rows


def _assignments(assignments: list[CommitteeAssignment]) -> list[list[str]]:
    return [
        [
            assignment.title,
            assignment.assignee.full_name if assignment.assignee else ROLE_LABELS.get(assignment.assignee_role, assignment.assignee_role or "не назначено"),
            _fmt_date(assignment.due_date),
            f"{STATUS_LABELS.get(assignment_effective_status(assignment), assignment_effective_status(assignment))} · {PRIORITY_LABELS.get(assignment.priority, assignment.priority)}",
        ]
        for assignment in assignments[:24]
    ]


def _remarks(remarks: list[Remark]) -> list[list[str]]:
    rows = []
    for remark in remarks[:18]:
        status = remark_effective_status(remark)
        rows.append([
            remark.section_key or "general",
            remark.text,
            remark.assignee.full_name if remark.assignee else "не назначен",
            f"{STATUS_LABELS.get(status, status)} · срок {_fmt_date(remark.due_date)}",
        ])
    return rows


def _history(versions: list[ProjectVersion], audit_entries: list[AuditLog]) -> list[list[str]]:
    rows = []
    for version in reversed(versions[-6:]):
        rows.append([
            _fmt_datetime(version.created_at),
            f"Версия {version.version_number}",
            version.version_type or "редакция проекта",
        ])
    for entry in audit_entries[:8]:
        rows.append([
            _fmt_datetime(entry.created_at),
            entry.action,
            entry.details or "",
        ])
    return rows


def _opening_basis(project: Project) -> str:
    decision = (
        CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
        .order_by(CommitteeDecision.meeting_date.desc().nullslast(), CommitteeDecision.created_at.desc())
        .first()
    )
    if decision:
        return f"{decision.committee_name or 'Коллегиальный орган'}, {decision.protocol_number or 'без протокола'}, {_fmt_date(decision.meeting_date)}"
    if project.initiative:
        return f"Инициатива {project.initiative.code}"
    return "основание открытия не указано"


def _decision_context(decision: CommitteeDecision, project: Project) -> str:
    if decision.entity_type == "project":
        return f"Проект {project.code}"
    if decision.entity_type == "change_request":
        change = ChangeRequest.query.get(decision.entity_id)
        return f"Изменение {change.code}" if change else "Изменение"
    if decision.entity_type == "closure":
        closure = ProjectClosure.query.get(decision.entity_id)
        return f"Закрытие {closure.project.code}" if closure and closure.project else "Закрытие"
    return decision.entity_type


def _user_name(user: User | None) -> str:
    return user.full_name if user else "не назначен"


def _fmt_date(value: date | None) -> str:
    if not value:
        return "не указано"
    return value.strftime("%d.%m.%Y")


def _fmt_datetime(value: datetime | None) -> str:
    if not value:
        return "не указано"
    return value.strftime("%d.%m.%Y %H:%M")


def _fmt_money(value, currency: str) -> str:
    amount = float(value or 0)
    rendered = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    return f"{rendered} {currency}"


class _PdfDocument:
    page_width = 595.28
    page_height = 841.89
    margin_left = 42
    margin_right = 42
    margin_top = 48
    margin_bottom = 50

    def __init__(self, title: str, subtitle: str = ""):
        self.title = title
        self.subtitle = subtitle
        self.pages: list[list[str]] = []
        self.used_chars: set[str] = set()
        self.y = 0.0
        self._new_page()

    @property
    def content_width(self) -> float:
        return self.page_width - self.margin_left - self.margin_right

    def cover(self, *, eyebrow: str, title: str, subtitle: str, meta: list[tuple[str, str]]) -> None:
        self._rect(0, 0, self.page_width, 145, fill=(12, 77, 162))
        self._text(self.margin_left, 58, eyebrow, 18, color=(255, 255, 255))
        self._text(self.margin_left, 92, title, 28, color=(255, 255, 255))
        self._wrapped(subtitle, self.margin_left, 124, self.content_width, 13, color=(221, 235, 255), line_height=17)
        self.y = 180
        self.key_values(meta)
        self.y += 12

    def section(self, title: str) -> None:
        self._ensure(48)
        self.y += 10
        self._rect(self.margin_left, self.y, self.content_width, 28, fill=(232, 240, 252))
        self._text(self.margin_left + 12, self.y + 19, title, 12, color=(12, 77, 162))
        self.y += 40

    def paragraph(self, text: str) -> None:
        self.y = self._wrapped(text, self.margin_left, self.y, self.content_width, 9, color=(65, 74, 88), line_height=13) + 8

    def key_values(self, rows: list[tuple[str, str]] | list[list[str]]) -> None:
        normalized = [[str(row[0]), str(row[1])] for row in rows]
        self.table(["Параметр", "Значение"], normalized, col_widths=[150, self.content_width - 150])

    def table(self, headers: list[str], rows: list[list[str]], col_widths: list[float] | None = None) -> None:
        if col_widths is None:
            weights = [1.0 for _ in headers]
            if len(headers) == 2:
                weights = [0.34, 0.66]
            elif len(headers) == 4:
                weights = [0.31, 0.24, 0.18, 0.27]
            elif len(headers) == 5:
                weights = [0.13, 0.37, 0.2, 0.14, 0.16]
            total = sum(weights)
            col_widths = [self.content_width * weight / total for weight in weights]
        self._ensure(44)
        self._draw_table_header(headers, col_widths)
        for row in rows:
            self._draw_table_row([str(item or "") for item in row], col_widths)
        self.y += 8

    def build(self) -> bytes:
        total = len(self.pages)
        for index, page in enumerate(self.pages, start=1):
            self._append_footer(page, index, total)
        font_path = _find_font_path()
        return _PdfWriter(self.pages, self.used_chars, font_path).build()

    def _new_page(self) -> None:
        self.pages.append([])
        self.y = self.margin_top
        self._append_header(self.pages[-1])

    def _ensure(self, height: float) -> None:
        if self.y + height > self.page_height - self.margin_bottom:
            self._new_page()

    def _draw_table_header(self, headers: list[str], col_widths: list[float]) -> None:
        row_h = 24
        self._ensure(row_h + 8)
        x = self.margin_left
        self._rect(x, self.y, self.content_width, row_h, fill=(12, 77, 162))
        for header, width in zip(headers, col_widths):
            self._text(x + 5, self.y + 16, header, 8, color=(255, 255, 255))
            x += width
        self.y += row_h

    def _draw_table_row(self, row: list[str], col_widths: list[float]) -> None:
        cell_lines = [
            _wrap_text(value, max(width - 10, 30), 8)
            for value, width in zip(row, col_widths)
        ]
        row_h = max(24, max(len(lines) for lines in cell_lines) * 11 + 10)
        self._ensure(row_h + 4)
        x = self.margin_left
        fill = (248, 250, 252) if int(self.y) % 2 == 0 else (255, 255, 255)
        self._rect(x, self.y, self.content_width, row_h, fill=fill, stroke=(226, 232, 240))
        for lines, width in zip(cell_lines, col_widths):
            self._rect(x, self.y, width, row_h, stroke=(226, 232, 240))
            line_y = self.y + 13
            for line in lines:
                self._text(x + 5, line_y, line, 8, color=(51, 65, 85))
                line_y += 11
            x += width
        self.y += row_h

    def _append_header(self, page: list[str]) -> None:
        page.append(_rect_cmd(0, 0, self.page_width, 30, self.page_height, fill=(12, 77, 162)))
        page.append(_text_cmd(self.margin_left, 20, "ProBank · Паспорт проекта", 9, self.page_height, color=(255, 255, 255)))
        self.used_chars.update("ProBank · Паспорт проекта")

    def _append_footer(self, page: list[str], index: int, total: int) -> None:
        text = f"Сформировано автоматически из данных ProBank · стр. {index}/{total}"
        page.append(_line_cmd(self.margin_left, self.page_height - 35, self.page_width - self.margin_right, self.page_height - 35, self.page_height, color=(203, 213, 225)))
        page.append(_text_cmd(self.margin_left, self.page_height - 20, text, 8, self.page_height, color=(100, 116, 139)))
        self.used_chars.update(text)

    def _text(self, x: float, y: float, text: str, size: float, color=(15, 23, 42)) -> None:
        clean = _clean_text(text)
        self.pages[-1].append(_text_cmd(x, y, clean, size, self.page_height, color=color))
        self.used_chars.update(clean)

    def _wrapped(self, text: str, x: float, y: float, width: float, size: float, color=(15, 23, 42), line_height: float = 13) -> float:
        lines = _wrap_text(_clean_text(text), width, size)
        self._ensure(len(lines) * line_height + 8)
        current_y = y
        for line in lines:
            self._text(x, current_y, line, size, color=color)
            current_y += line_height
        return current_y

    def _rect(self, x: float, y: float, w: float, h: float, fill=None, stroke=None) -> None:
        self.pages[-1].append(_rect_cmd(x, y, w, h, self.page_height, fill=fill, stroke=stroke))


class _PdfWriter:
    def __init__(self, pages: list[list[str]], used_chars: set[str], font_path: Path | None):
        self.pages = pages
        self.used_chars = {char for char in used_chars if 0 < ord(char) <= 0xFFFF}
        self.font_path = font_path

    def build(self) -> bytes:
        font_bytes = self.font_path.read_bytes() if self.font_path else b""
        cid_map = _cid_to_gid_map(self.font_path, self.used_chars) if self.font_path else b"\x00\x00" * 256
        tounicode = _to_unicode_cmap(self.used_chars)
        content_streams = ["".join(page).encode("utf-8") for page in self.pages]
        n_pages = len(content_streams)

        objects: dict[int, bytes] = {}
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        page_start = 9 + n_pages
        kids = " ".join(f"{page_start + index} 0 R" for index in range(n_pages))
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode("ascii")
        objects[3] = _stream(font_bytes, extra=f"/Length1 {len(font_bytes)}") if font_bytes else b"<<>>"
        objects[4] = _stream(cid_map)
        objects[5] = _stream(tounicode.encode("ascii"))
        objects[6] = (
            b"<< /Type /FontDescriptor /FontName /ProBankSans /Flags 32 "
            b"/FontBBox [-665 -325 2000 1040] /ItalicAngle 0 /Ascent 905 /Descent -212 "
            b"/CapHeight 718 /StemV 80 /FontFile2 3 0 R >>"
        )
        objects[7] = (
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ProBankSans "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            b"/FontDescriptor 6 0 R /DW 520 /CIDToGIDMap 4 0 R >>"
        )
        objects[8] = (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /ProBankSans "
            b"/Encoding /Identity-H /DescendantFonts [7 0 R] /ToUnicode 5 0 R >>"
        )
        for index, content in enumerate(content_streams):
            objects[9 + index] = _stream(content)
        for index in range(n_pages):
            objects[page_start + index] = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] "
                f"/Resources << /Font << /F1 8 0 R >> >> /Contents {9 + index} 0 R >>"
            ).encode("ascii")

        return _assemble_pdf(objects)


def _rect_cmd(x, y, w, h, page_h, fill=None, stroke=None) -> str:
    parts = ["q"]
    if fill:
        parts.append(_color(fill, "rg"))
    if stroke:
        parts.append(_color(stroke, "RG"))
    py = page_h - y - h
    op = "B" if fill and stroke else "f" if fill else "S"
    parts.append(f"{x:.2f} {py:.2f} {w:.2f} {h:.2f} re {op}")
    parts.append("Q")
    return "\n".join(parts) + "\n"


def _line_cmd(x1, y1, x2, y2, page_h, color=(0, 0, 0)) -> str:
    return f"q {_color(color, 'RG')} 0.7 w {x1:.2f} {page_h - y1:.2f} m {x2:.2f} {page_h - y2:.2f} l S Q\n"


def _text_cmd(x, y, text, size, page_h, color=(0, 0, 0)) -> str:
    hex_text = _clean_text(text).encode("utf-16-be").hex().upper()
    return f"BT /F1 {size:.2f} Tf {_color(color, 'rg')} 1 0 0 1 {x:.2f} {page_h - y:.2f} Tm <{hex_text}> Tj ET\n"


def _color(color, operator: str) -> str:
    r, g, b = [max(0, min(255, int(value))) / 255 for value in color]
    return f"{r:.4f} {g:.4f} {b:.4f} {operator}"


def _wrap_text(text: str, width: float, size: float) -> list[str]:
    words = _clean_text(text).split()
    if not words:
        return [""]
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if _measure(candidate, size) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _measure(text: str, size: float) -> float:
    width = 0.0
    for char in text:
        if char.isspace():
            width += 0.28
        elif char in ".,:;!|/\\'\"()[]{}-–—":
            width += 0.32
        elif ord(char) < 128:
            width += 0.52
        else:
            width += 0.56
    return width * size


def _clean_text(value) -> str:
    text = str(value or "")
    replacements = {
        "\u00a0": " ",
        "\u2022": "-",
        "\u2011": "-",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return " ".join(text.split())


def _find_font_path() -> Path | None:
    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/calibri.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
    ]
    configured = current_app.config.get("PDF_FONT_PATH") if current_app else None
    if configured:
        candidates.insert(0, Path(configured))
    return next((path for path in candidates if path.exists()), None)


def _cid_to_gid_map(font_path: Path | None, chars: set[str]) -> bytes:
    if not font_path:
        return b"\x00\x00" * 256
    font = _TrueTypeFont(font_path.read_bytes())
    codepoints = sorted({ord(char) for char in chars if 0 < ord(char) <= 0xFFFF} | {32})
    max_cid = max(codepoints, default=255)
    data = bytearray((max_cid + 1) * 2)
    for codepoint in codepoints:
        glyph_id = font.glyph_id(codepoint)
        data[codepoint * 2 : codepoint * 2 + 2] = struct.pack(">H", glyph_id)
    return bytes(data)


def _to_unicode_cmap(chars: set[str]) -> str:
    codepoints = sorted({ord(char) for char in chars if 0 < ord(char) <= 0xFFFF} | {32})
    chunks = []
    for index in range(0, len(codepoints), 90):
        subset = codepoints[index : index + 90]
        lines = "\n".join(f"<{code:04X}> <{code:04X}>" for code in subset)
        chunks.append(f"{len(subset)} beginbfchar\n{lines}\nendbfchar")
    body = "\n".join(chunks)
    return f"""/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /ProBankSans-UTF16 def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
{body}
endcmap
CMapName currentdict /CMap defineresource pop
end
end"""


class _TrueTypeFont:
    def __init__(self, data: bytes):
        self.data = data
        self.tables = self._tables()
        self.cmap = self._parse_cmap()

    def glyph_id(self, codepoint: int) -> int:
        return self.cmap.get(codepoint, 0)

    def _tables(self) -> dict[str, tuple[int, int]]:
        num_tables = struct.unpack_from(">H", self.data, 4)[0]
        tables = {}
        offset = 12
        for _ in range(num_tables):
            tag = self.data[offset : offset + 4].decode("latin1")
            table_offset = struct.unpack_from(">I", self.data, offset + 8)[0]
            length = struct.unpack_from(">I", self.data, offset + 12)[0]
            tables[tag] = (table_offset, length)
            offset += 16
        return tables

    def _parse_cmap(self) -> dict[int, int]:
        if "cmap" not in self.tables:
            return {}
        cmap_offset, _length = self.tables["cmap"]
        num_tables = struct.unpack_from(">H", self.data, cmap_offset + 2)[0]
        subtables = []
        for index in range(num_tables):
            record = cmap_offset + 4 + index * 8
            platform_id, encoding_id, sub_offset = struct.unpack_from(">HHI", self.data, record)
            absolute = cmap_offset + sub_offset
            fmt = struct.unpack_from(">H", self.data, absolute)[0]
            subtables.append((fmt, platform_id, encoding_id, absolute))
        for fmt, _platform, _encoding, absolute in sorted(subtables, reverse=True):
            if fmt == 12:
                return self._parse_cmap12(absolute)
        for fmt, _platform, _encoding, absolute in subtables:
            if fmt == 4:
                return self._parse_cmap4(absolute)
        return {}

    def _parse_cmap12(self, offset: int) -> dict[int, int]:
        groups = struct.unpack_from(">I", self.data, offset + 12)[0]
        mapping = {}
        cursor = offset + 16
        for _ in range(groups):
            start_char, end_char, start_gid = struct.unpack_from(">III", self.data, cursor)
            for codepoint in range(start_char, min(end_char, 0xFFFF) + 1):
                mapping[codepoint] = start_gid + (codepoint - start_char)
            cursor += 12
        return mapping

    def _parse_cmap4(self, offset: int) -> dict[int, int]:
        seg_count = struct.unpack_from(">H", self.data, offset + 6)[0] // 2
        end_codes_offset = offset + 14
        start_codes_offset = end_codes_offset + seg_count * 2 + 2
        deltas_offset = start_codes_offset + seg_count * 2
        range_offsets_offset = deltas_offset + seg_count * 2
        mapping = {}
        for index in range(seg_count):
            end_code = struct.unpack_from(">H", self.data, end_codes_offset + index * 2)[0]
            start_code = struct.unpack_from(">H", self.data, start_codes_offset + index * 2)[0]
            delta = struct.unpack_from(">h", self.data, deltas_offset + index * 2)[0]
            range_offset = struct.unpack_from(">H", self.data, range_offsets_offset + index * 2)[0]
            if start_code == 0xFFFF and end_code == 0xFFFF:
                continue
            for codepoint in range(start_code, min(end_code, 0xFFFF) + 1):
                if range_offset == 0:
                    glyph_id = (codepoint + delta) % 65536
                else:
                    glyph_index_offset = range_offsets_offset + index * 2 + range_offset + (codepoint - start_code) * 2
                    glyph_id = struct.unpack_from(">H", self.data, glyph_index_offset)[0]
                    if glyph_id:
                        glyph_id = (glyph_id + delta) % 65536
                if glyph_id:
                    mapping[codepoint] = glyph_id
        return mapping


def _stream(data: bytes, extra: str = "") -> bytes:
    extra_part = f" {extra}" if extra else ""
    return f"<< /Length {len(data)}{extra_part} >>\nstream\n".encode("ascii") + data + b"\nendstream"


def _assemble_pdf(objects: dict[int, bytes]) -> bytes:
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id in range(1, max(objects) + 1):
        offsets.append(len(output))
        output.extend(f"{object_id} 0 obj\n".encode("ascii"))
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(output)
