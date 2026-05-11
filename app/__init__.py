from pathlib import Path

from flask import Flask

from config import Config, INSTANCE_DIR

from .demo_seed import register_cli
from .extensions import csrf, db
from .services.current_user import current_user_options, get_current_user, user_display


def create_app(config_class=Config):
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(config_class)
    register_cli(app)

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)

    from .routes.ai_api import bp as ai_api_bp
    from .routes.assignments import bp as assignments_bp
    from .routes.changes import bp as changes_bp
    from .routes.closures import bp as closures_bp
    from .routes.gantt import bp as gantt_bp
    from .routes.gantt_api import bp as gantt_api_bp
    from .routes.initiatives import bp as initiatives_bp
    from .routes.main import bp as main_bp
    from .routes.management_api import bp as management_api_bp
    from .routes.projects import bp as projects_bp
    from .routes.remarks import bp as remarks_bp
    from .routes.tasks import bp as tasks_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(initiatives_bp, url_prefix="/initiatives")
    app.register_blueprint(projects_bp, url_prefix="/projects")
    app.register_blueprint(tasks_bp, url_prefix="/tasks")
    app.register_blueprint(assignments_bp, url_prefix="/assignments")
    app.register_blueprint(changes_bp, url_prefix="/changes")
    app.register_blueprint(closures_bp, url_prefix="/closures")
    app.register_blueprint(remarks_bp, url_prefix="/remarks")
    app.register_blueprint(ai_api_bp, url_prefix="/api")
    app.register_blueprint(management_api_bp)
    app.register_blueprint(gantt_bp)
    app.register_blueprint(gantt_api_bp)

    @app.context_processor
    def inject_current_user():
        user = get_current_user()
        return {
            "current_user": user,
            "current_user_profile": user_display(user),
            "current_user_options": current_user_options(),
        }

    with app.app_context():
        db.create_all()
        _ensure_sqlite_columns()
        _seed_minimal_data()
        _ensure_user_profile_seed()
        _ensure_committee_assignments_seed()
        _ensure_document_output_seed()
        _ensure_remarks_seed()

    return app


def _ensure_sqlite_columns():
    from sqlalchemy import inspect, text

    statements = {
        "tasks": {
            "parent_task_id": "ALTER TABLE tasks ADD COLUMN parent_task_id INTEGER",
            "start_date": "ALTER TABLE tasks ADD COLUMN start_date DATE",
        },
        "projects": {
            "initiative_id": "ALTER TABLE projects ADD COLUMN initiative_id INTEGER",
            "expected_effect": "ALTER TABLE projects ADD COLUMN expected_effect TEXT",
            "risk_summary": "ALTER TABLE projects ADD COLUMN risk_summary TEXT",
            "scope_summary": "ALTER TABLE projects ADD COLUMN scope_summary TEXT",
        },
        "document_attachments": {
            "group_key": "ALTER TABLE document_attachments ADD COLUMN group_key VARCHAR(64)",
            "document_type": "ALTER TABLE document_attachments ADD COLUMN document_type VARCHAR(64) NOT NULL DEFAULT 'other'",
            "document_status": "ALTER TABLE document_attachments ADD COLUMN document_status VARCHAR(32) NOT NULL DEFAULT 'draft'",
            "version": "ALTER TABLE document_attachments ADD COLUMN version VARCHAR(32) NOT NULL DEFAULT 'v1'",
            "title": "ALTER TABLE document_attachments ADD COLUMN title VARCHAR(255)",
            "related_output_type": "ALTER TABLE document_attachments ADD COLUMN related_output_type VARCHAR(64)",
            "related_output_id": "ALTER TABLE document_attachments ADD COLUMN related_output_id INTEGER",
        },
        "users": {
            "employee_number": "ALTER TABLE users ADD COLUMN employee_number VARCHAR(32)",
            "department": "ALTER TABLE users ADD COLUMN department VARCHAR(120)",
            "position": "ALTER TABLE users ADD COLUMN position VARCHAR(120)",
            "status": "ALTER TABLE users ADD COLUMN status VARCHAR(32) NOT NULL DEFAULT 'active'",
        },
    }

    try:
        inspector = inspect(db.engine)
        for table_name, columns in statements.items():
            existing = {item["name"] for item in inspector.get_columns(table_name)}
            for column_name, sql in columns.items():
                if column_name not in existing:
                    db.session.execute(text(sql))
                    db.session.commit()

        db.session.execute(
            text(
                "UPDATE projects SET status='draft' WHERE status='planning'"
            )
        )
        db.session.execute(
            text(
                "UPDATE projects SET status='closed' WHERE status='completed'"
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()


def _ensure_user_profile_seed():
    from .services.current_user import department_for_role, position_for_role
    from .models import User

    changed = False
    for user in User.query.order_by(User.id).all():
        if not user.employee_number:
            user.employee_number = f"PB-{user.id:05d}"
            changed = True
        if not user.department:
            user.department = department_for_role(user.role)
            changed = True
        if not user.position:
            user.position = position_for_role(user.role)
            changed = True
        if not user.status:
            user.status = "active"
            changed = True
    if changed:
        db.session.commit()


def _seed_minimal_data():
    from datetime import date, timedelta
    from decimal import Decimal

    from .models import (
        BudgetLine,
        ChangeRequest,
        CommitteeAssignment,
        CommitteeDecision,
        EffectMetric,
        Initiative,
        Project,
        ProjectRisk,
        Task,
        User,
    )
    from .utils import create_project_version, ensure_project_approvals, log_audit

    if any(
        model.query.first() is not None
        for model in (User, Initiative, Project, Task, ChangeRequest)
    ):
        return

    if User.query.first() is None:
        db.session.add_all(
            [
                User(
                    full_name="Алексей Орлов",
                    email="a.orlov@bank.local",
                    role="project_manager",
                    employee_number="PB-10001",
                    department="Проектный офис",
                    position="Руководитель проекта",
                ),
                User(
                    full_name="Елена Смирнова",
                    email="e.smirnova@bank.local",
                    role="finance",
                    employee_number="PB-10002",
                    department="Финансовый департамент",
                    position="Финансовый контролер",
                ),
                User(
                    full_name="Мария Ким",
                    email="m.kim@bank.local",
                    role="participant",
                    employee_number="PB-10003",
                    department="Проектная команда",
                    position="Участник проекта",
                ),
            ]
        )
        db.session.commit()

    initiative = Initiative.query.order_by(Initiative.id).first()
    if initiative is None:
        initiative = Initiative(
            code="INIT-CORE",
            name="Инициатива модернизации ядра учета",
            description=(
                "Инициатива по запуску проектного контура для банковской системы "
                "с управлением бюджетом, сроками, рисками и согласованиями."
            ),
            sponsor_name="Заместитель председателя правления",
            business_owner="Корпоративный блок",
            expected_budget=Decimal("4500000.00"),
            currency="RUB",
            expected_effect=(
                "Сокращение времени согласований и повышение прозрачности "
                "управленческих решений по проектному портфелю."
            ),
            target_start_date=date.today(),
            target_end_date=date.today() + timedelta(days=180),
            status="approved",
            priority="high",
        )
        db.session.add(initiative)
        db.session.commit()
        db.session.add(
            CommitteeDecision(
                entity_type="initiative",
                entity_id=initiative.id,
                decision_type="initiative",
                committee_name="Инвестиционный комитет",
                protocol_number="IC-01/2026",
                meeting_date=date.today(),
                status="approved",
                summary="Инициатива одобрена к открытию проекта.",
            )
        )
        log_audit("initiative", initiative.id, "created", "Инициатива создана сидом.")
        db.session.commit()

    project = Project.query.order_by(Project.id).first()
    if project is None:
        project = Project(
            initiative_id=initiative.id,
            code="CORE",
            name="Модернизация ядра учета",
            description=(
                "Пилот внедрения ИС управления проектами: согласования, бюджет, "
                "контроль сроков, версионность и аудит."
            ),
            expected_effect=initiative.expected_effect,
            risk_summary="Зависимость от смежных ИТ-контуров и длительность согласований.",
            scope_summary="Архитектура, интеграции, миграция процессов, аналитика.",
            budget_amount=Decimal("4500000.00"),
            currency="RUB",
            cost_center="CC-IB-01",
            department="Корпоративный блок",
            status="internal_review",
            risk_level="medium",
            start_date=date.today(),
            end_date=date.today() + timedelta(days=180),
        )
        db.session.add(project)
        db.session.commit()
        initiative.status = "project_created"
        db.session.add(
            CommitteeDecision(
                entity_type="project",
                entity_id=project.id,
                decision_type="project_open",
                committee_name="Проектный комитет",
                protocol_number="PC-01/2026",
                meeting_date=date.today(),
                status="approved",
                summary="Открытие проекта поддержано при условии завершения внутренних согласований.",
            )
        )
        log_audit("project", project.id, "created", "Проект создан из инициативы.")
        db.session.commit()
    elif project.initiative_id is None:
        project.initiative_id = initiative.id
        db.session.commit()

    ensure_project_approvals(project)

    if not project.versions:
        create_project_version(project, version_type="baseline")
        log_audit("project", project.id, "version_created", "Сформирована базовая версия.")
        db.session.commit()

    if not project.budget_lines:
        db.session.add_all(
            [
                BudgetLine(
                    project_id=project.id,
                    category="Лицензии и ПО",
                    description="Инструменты управления портфелем и аналитикой.",
                    amount=Decimal("1500000.00"),
                ),
                BudgetLine(
                    project_id=project.id,
                    category="Внутренняя разработка",
                    description="Аналитика, backend, интеграции, UI.",
                    amount=Decimal("2200000.00"),
                ),
                BudgetLine(
                    project_id=project.id,
                    category="Резерв по рискам",
                    description="Буфер на изменения состава работ.",
                    amount=Decimal("800000.00"),
                ),
            ]
        )
        db.session.commit()

    if not project.effect_metrics:
        db.session.add_all(
            [
                EffectMetric(
                    project_id=project.id,
                    metric_name="Срок подготовки пакета на комитет",
                    baseline_value="15",
                    target_value="7",
                    actual_value="",
                    unit="раб. дней",
                ),
                EffectMetric(
                    project_id=project.id,
                    metric_name="Доля проектов с историей изменений",
                    baseline_value="0",
                    target_value="100",
                    actual_value="",
                    unit="%",
                ),
            ]
        )
        db.session.commit()

    if not project.risks:
        db.session.add(
            ProjectRisk(
                project_id=project.id,
                title="Задержка внутреннего согласования",
                description="Риск увеличения срока открытия проекта из-за длительной отработки замечаний.",
                probability="medium",
                impact="high",
                status="monitoring",
                mitigation_plan="Еженедельный контроль статусов и единый пакет замечаний.",
                owner_name="Руководитель проекта",
            )
        )
        db.session.commit()

    if Task.query.first() is None:
        manager = User.query.filter_by(role="project_manager").first() or User.query.first()
        db.session.add_all(
            [
                Task(
                    project_id=project.id,
                    key=f"{project.code}-1",
                    title="Отработать замечания финансового департамента",
                    description="Подготовить бюджетные статьи и уточнить экономический эффект.",
                    type_="task",
                    status="in_progress",
                    priority="high",
                    assignee_id=manager.id if manager else None,
                    story_points=5,
                    estimated_cost=Decimal("120000.00"),
                    start_date=date.today(),
                    due_date=date.today() + timedelta(days=10),
                ),
                Task(
                    project_id=project.id,
                    key=f"{project.code}-2",
                    title="Сформировать пакет материалов на проектный комитет",
                    description="Подготовить версию параметров проекта и свод по рискам.",
                    type_="task",
                    status="todo",
                    priority="medium",
                    assignee_id=manager.id if manager else None,
                    story_points=3,
                    estimated_cost=Decimal("80000.00"),
                    start_date=date.today() + timedelta(days=5),
                    due_date=date.today() + timedelta(days=12),
                ),
            ]
        )
        db.session.commit()

    if not ChangeRequest.query.filter_by(project_id=project.id).first():
        db.session.add(
            ChangeRequest(
                project_id=project.id,
                code="CHG-CORE-1",
                title="Расширение состава работ по аналитике",
                description="Требуется добавить управленческую аналитику по инициативам и согласованиям.",
                status="review",
                old_budget_amount=project.budget_amount,
                new_budget_amount=project.budget_amount + Decimal("350000.00"),
                old_start_date=project.start_date,
                new_start_date=project.start_date,
                old_end_date=project.end_date,
                new_end_date=(project.end_date + timedelta(days=21)) if project.end_date else None,
                old_effect=project.expected_effect,
                new_effect=(project.expected_effect or "") + " Добавлена аналитика по инициативам.",
                old_risk_summary=project.risk_summary,
                new_risk_summary=(project.risk_summary or "") + " Повышена нагрузка на команду аналитики.",
                old_scope_summary=project.scope_summary,
                new_scope_summary=(project.scope_summary or "") + " Дополнительно: реестр согласований и закрытий.",
            )
        )
        db.session.commit()

    if not CommitteeAssignment.query.filter_by(project_id=project.id).first():
        project_decision = (
            CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
            .order_by(CommitteeDecision.created_at.desc())
            .first()
        )
        assignee = User.query.filter_by(role="project_manager").order_by(User.id).first()
        if project_decision is not None:
            assignment = CommitteeAssignment(
                project_id=project.id,
                initiative_id=initiative.id,
                committee_decision_id=project_decision.id,
                related_output_type="project_open",
                related_output_id=project.id,
                title="Актуализировать паспорт проекта с учетом замечаний",
                description=(
                    "Подготовить обновленный паспорт проекта, уточнить дорожную карту "
                    "и приложить свод по критичным рискам к повторному рассмотрению."
                ),
                assignee_user_id=assignee.id if assignee else None,
                assignee_role="project_manager",
                due_date=date.today() + timedelta(days=7),
                status="new",
                priority="high",
                created_by="system",
                source="minimal_seed",
                sort_order=1,
            )
            db.session.add(assignment)
            db.session.flush()
            log_audit(
                "committee_assignment",
                assignment.id,
                "created",
                "Создано базовое поручение коллегиального органа в минимальном seed.",
            )
            db.session.commit()


def _ensure_committee_assignments_seed():
    from datetime import timedelta

    from .models import (
        ChangeRequest,
        CommitteeAssignment,
        CommitteeDecision,
        Initiative,
        Project,
        ProjectClosure,
        User,
    )
    from .utils import log_audit

    if CommitteeAssignment.query.first() is not None:
        return

    decisions = (
        CommitteeDecision.query.order_by(
            CommitteeDecision.meeting_date.asc().nullslast(),
            CommitteeDecision.created_at.asc(),
            CommitteeDecision.id.asc(),
        )
        .all()
    )
    if not decisions:
        return

    users_by_role = {}
    for role in ("project_manager", "project_office", "finance", "business", "it_manager"):
        users_by_role[role] = User.query.filter_by(role=role).order_by(User.id).first()

    title_sets = {
        "initiative": [
            "Подготовить уточненный расчет эффекта",
            "Подготовить материалы к повторному рассмотрению",
            "Согласовать архитектурное решение с проектным офисом",
            "Уточнить ресурсный план инициативы",
        ],
        "project": [
            "Актуализировать паспорт проекта с учетом замечаний",
            "Доработать ресурсный план по ИТ-команде",
            "Подтвердить контрольную точку запуска проекта",
            "Подготовить комплект материалов на повторный комитет",
        ],
        "change_request": [
            "Уточнить расчет эффекта по изменению",
            "Доработать обоснование изменения сроков",
            "Согласовать архитектурное решение по изменению",
            "Подготовить материалы к повторному рассмотрению изменения",
        ],
        "closure": [
            "Подтвердить фактический эффект проекта",
            "Закрыть замечания по итоговому отчету",
            "Подготовить комплект материалов на закрытие проекта",
            "Актуализировать статус исполнения итоговых мероприятий",
        ],
    }
    role_cycle = {
        "initiative": ["project_office", "business", "finance", "project_office"],
        "project": ["project_manager", "finance", "it_manager", "project_office"],
        "change_request": ["project_manager", "business", "finance", "it_manager"],
        "closure": ["project_manager", "project_office", "finance", "business"],
    }
    status_cycle = [
        ("completed", 7),
        ("in_progress", 10),
        ("new", 14),
        ("overdue", -5),
        ("completed", 5),
        ("in_progress", 9),
        ("removed", 4),
        ("overdue", -9),
    ]

    created = []
    per_decision_index = {}

    for index, decision in enumerate(decisions):
        entity_type = decision.entity_type
        if entity_type not in {"initiative", "project", "change_request", "closure"}:
            continue

        project = None
        initiative = None
        related_output_type = None
        related_output_id = None

        if entity_type == "initiative":
            initiative = Initiative.query.get(decision.entity_id)
            related_output_type = "initiative"
            related_output_id = initiative.id if initiative else None
        elif entity_type == "project":
            project = Project.query.get(decision.entity_id)
            initiative = project.initiative if project else None
            related_output_type = "project_open"
            related_output_id = project.id if project else None
        elif entity_type == "change_request":
            change = ChangeRequest.query.get(decision.entity_id)
            project = change.project if change else None
            initiative = project.initiative if project else None
            related_output_type = "change_request"
            related_output_id = change.id if change else None
        elif entity_type == "closure":
            closure = ProjectClosure.query.get(decision.entity_id)
            project = closure.project if closure else None
            initiative = project.initiative if project else None
            related_output_type = "closure"
            related_output_id = closure.id if closure else None

        if project is None and initiative is None:
            continue

        slot = per_decision_index.get(decision.id, 0)
        per_decision_index[decision.id] = slot + 1
        titles = title_sets[entity_type]
        title = titles[slot % len(titles)]
        assignee_role = role_cycle[entity_type][slot % len(role_cycle[entity_type])]
        assignee = users_by_role.get(assignee_role)
        status, due_shift = status_cycle[index % len(status_cycle)]
        due_base = decision.meeting_date or decision.created_at.date()
        due_date = due_base + timedelta(days=due_shift)
        priority = "high" if status in {"overdue", "in_progress"} or decision.status == "rework" else "medium"
        description = (
            decision.summary
            or "Исполнить поручение коллегиального органа и актуализировать материалы по связанному контуру."
        )
        resolution_note = ""
        if status == "completed":
            resolution_note = "Исполнение подтверждено, материалы и связанные параметры карточки обновлены."
        elif status == "removed":
            resolution_note = "Поручение снято с контроля после фиксации решения и закрытия замечаний."

        assignment = CommitteeAssignment(
            project_id=project.id if project else None,
            initiative_id=initiative.id if initiative else None,
            committee_decision_id=decision.id,
            related_output_type=related_output_type,
            related_output_id=related_output_id,
            title=title,
            description=description,
            assignee_user_id=assignee.id if assignee else None,
            assignee_role=assignee_role,
            due_date=due_date,
            status=status,
            priority=priority,
            created_by=decision.committee_name or "system",
            source="compatibility_backfill",
            resolution_note=resolution_note,
            sort_order=slot + 1,
        )
        if status == "completed":
            assignment.completed_at = decision.created_at
            assignment.completed_by = assignee.full_name if assignee else "system"
        db.session.add(assignment)
        db.session.flush()
        log_audit(
            "committee_assignment",
            assignment.id,
            "created",
            f"Поручение создано при миграции демо-контура из решения {decision.protocol_number or decision.id}.",
            actor="system",
        )
        created.append(assignment)

    if created:
        db.session.commit()


def _ensure_document_output_seed():
    from .models import (
        ChangeRequest,
        CommitteeDecision,
        DocumentAttachment,
        Initiative,
        Project,
        ProjectClosure,
    )
    from .utils import (
        ensure_document_record_for_attachment,
        get_entity_output,
        get_or_create_management_output,
        infer_document_type,
        normalize_output_type,
    )

    def latest_decision(entity_type, entity_id):
        return (
            CommitteeDecision.query.filter_by(entity_type=entity_type, entity_id=entity_id)
            .order_by(CommitteeDecision.created_at.desc(), CommitteeDecision.id.desc())
            .first()
        )

    for initiative in Initiative.query.order_by(Initiative.id).all():
        decision = latest_decision("initiative", initiative.id)
        get_or_create_management_output(
            "initiative",
            "initiative",
            initiative.id,
            initiative_id=initiative.id,
            title=f"Рассмотрение инициативы {initiative.code}",
            status=decision.status if decision else initiative.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "system",
        )

    for project in Project.query.order_by(Project.id).all():
        decision = (
            CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
            .order_by(CommitteeDecision.created_at.desc(), CommitteeDecision.id.desc())
            .first()
        )
        get_or_create_management_output(
            "opening",
            "project",
            project.id,
            project_id=project.id,
            initiative_id=project.initiative_id,
            title=f"Открытие проекта {project.code}",
            status=decision.status if decision else project.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "system",
        )

    for change in ChangeRequest.query.order_by(ChangeRequest.id).all():
        decision = latest_decision("change_request", change.id)
        get_or_create_management_output(
            "change",
            "change_request",
            change.id,
            project_id=change.project_id,
            initiative_id=change.project.initiative_id if change.project else None,
            title=f"{change.code}: {change.title}",
            status=decision.status if decision else change.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "system",
        )

    for closure in ProjectClosure.query.order_by(ProjectClosure.id).all():
        decision = latest_decision("closure", closure.id)
        get_or_create_management_output(
            "closure",
            "closure",
            closure.id,
            project_id=closure.project_id,
            initiative_id=closure.project.initiative_id if closure.project else None,
            title=f"Закрытие проекта {closure.project.code if closure.project else closure.id}",
            status=decision.status if decision else closure.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "system",
        )

    for attachment in DocumentAttachment.query.order_by(DocumentAttachment.id).all():
        related_output_type = attachment.related_output_type
        related_output_id = attachment.related_output_id
        project_id = None
        initiative_id = None

        if attachment.entity_type == "initiative":
            initiative_id = attachment.entity_id
            related_output_type = related_output_type or "initiative"
            related_output_id = related_output_id or attachment.entity_id
        elif attachment.entity_type == "project":
            project = Project.query.get(attachment.entity_id)
            project_id = project.id if project else None
            initiative_id = project.initiative_id if project else None
            related_output_type = related_output_type or "opening"
            related_output_id = related_output_id or attachment.entity_id
        elif attachment.entity_type == "change_request":
            change = ChangeRequest.query.get(attachment.entity_id)
            project_id = change.project_id if change else None
            initiative_id = change.project.initiative_id if change and change.project else None
            related_output_type = related_output_type or "change"
            related_output_id = related_output_id or attachment.entity_id
        elif attachment.entity_type == "closure":
            closure = ProjectClosure.query.get(attachment.entity_id)
            project_id = closure.project_id if closure else None
            initiative_id = closure.project.initiative_id if closure and closure.project else None
            related_output_type = related_output_type or "closure"
            related_output_id = related_output_id or attachment.entity_id

        attachment.related_output_type = normalize_output_type(related_output_type) if related_output_type else None
        attachment.related_output_id = related_output_id
        inferred_document_type = infer_document_type(
            attachment.entity_type,
            attachment.group_key,
            attachment.related_output_type,
        )
        if not attachment.document_type or attachment.document_type == "other":
            attachment.document_type = inferred_document_type
        attachment.document_status = attachment.document_status or "draft"
        attachment.version = attachment.version or "v1"
        attachment.title = attachment.title or attachment.original_name

        output = None
        if attachment.related_output_type and attachment.related_output_id:
            output = get_entity_output(
                attachment.entity_type,
                attachment.entity_id,
                attachment.related_output_type,
            )
        ensure_document_record_for_attachment(
            attachment,
            document_type=attachment.document_type,
            status=attachment.document_status,
            version=attachment.version,
            title=attachment.title,
            project_id=project_id,
            initiative_id=initiative_id,
            related_output_type=attachment.related_output_type,
            related_output_id=attachment.related_output_id,
            output=output,
            created_by=attachment.uploaded_by,
        )

    db.session.commit()


def _ensure_remarks_seed():
    from datetime import date, timedelta

    from .models import (
        ChangeRequest,
        CommitteeDecision,
        Initiative,
        Project,
        ProjectApproval,
        ProjectClosure,
        Remark,
        User,
    )
    from .utils import get_entity_output, log_audit, normalize_output_type

    role_users = {
        role: User.query.filter_by(role=role).order_by(User.id).first()
        for role in ("project_manager", "finance", "business", "project_office", "it_manager")
    }
    status_cycle = ["resolved", "in_progress", "new", "overdue", "resolved", "in_progress"]
    due_cycle = [None, 5, 9, -4, None, 2]
    created = []

    def add_remark(
        *,
        entity_type,
        entity_id,
        project=None,
        initiative=None,
        output_type=None,
        output_id=None,
        section_key="general",
        author=None,
        assignee=None,
        text,
        status="new",
        due_shift=None,
        resolution="",
    ):
        output = None
        if output_type and output_id:
            output = get_entity_output(entity_type, entity_id, output_type)
        remark = Remark(
            related_entity_type=entity_type,
            related_entity_id=entity_id,
            project_id=project.id if project else None,
            initiative_id=initiative.id if initiative else None,
            output_id=output.id if output else None,
            related_output_type=normalize_output_type(output_type) if output_type else None,
            related_output_id=output_id,
            section_key=section_key,
            author_user_id=author.id if author else None,
            assignee_user_id=assignee.id if assignee else None,
            text=text,
            status=status,
            due_date=(date.today() + timedelta(days=due_shift)) if due_shift is not None else None,
            resolution_comment=resolution,
        )
        db.session.add(remark)
        db.session.flush()
        log_audit(
            "remark",
            remark.id,
            "created",
            f"Создано замечание по разделу {section_key}.",
            actor=author.full_name if author else "system",
        )
        created.append(remark)

    def ensure_status_coverage():
        existing_statuses = {remark.status for remark in Remark.query.all()}
        missing_statuses = [
            status
            for status in ("new", "in_progress", "resolved", "rejected", "overdue")
            if status not in existing_statuses
        ]
        if not missing_statuses:
            return

        project = Project.query.order_by(Project.id).first()
        change = ChangeRequest.query.order_by(ChangeRequest.id).first()
        closure = ProjectClosure.query.order_by(ProjectClosure.id).first()
        initiative = Initiative.query.order_by(Initiative.id).first()
        contexts = [
            ("project", project.id if project else None, project, project.initiative if project else None, "opening", project.id if project else None, "documents"),
            (
                "change_request",
                change.id if change else None,
                change.project if change else project,
                change.project.initiative if change and change.project else initiative,
                "change",
                change.id if change else None,
                "change",
            ),
            (
                "closure",
                closure.id if closure else None,
                closure.project if closure else project,
                closure.project.initiative if closure and closure.project else initiative,
                "closure",
                closure.id if closure else None,
                "closure",
            ),
            ("initiative", initiative.id if initiative else None, None, initiative, "initiative", initiative.id if initiative else None, "summary"),
        ]
        texts = {
            "new": "Проверить полноту пакета материалов и указать недостающие документы до передачи на рассмотрение.",
            "in_progress": "Актуализировать ресурсный план и подтвердить доступность ключевых участников проектной команды.",
            "resolved": "Замечание по расчету эффекта отработано, обновленная версия материалов приложена к карточке.",
            "rejected": "Замечание отклонено после повторной проверки: требование не относится к текущему периметру выхода.",
            "overdue": "Просрочена отработка замечания по финансовому обоснованию и срокам достижения эффекта.",
        }
        for index, status in enumerate(missing_statuses):
            entity_type, entity_id, project_item, initiative_item, output_type, output_id, section_key = contexts[index % len(contexts)]
            if not entity_id:
                continue
            add_remark(
                entity_type=entity_type,
                entity_id=entity_id,
                project=project_item,
                initiative=initiative_item,
                output_type=output_type,
                output_id=output_id,
                section_key=section_key,
                author=role_users.get("project_office"),
                assignee=role_users.get("project_manager") or role_users.get("finance"),
                text=texts[status],
                status=status,
                due_shift=-3 if status == "overdue" else (None if status in {"resolved", "rejected"} else 4 + index),
                resolution=(
                    "Результат отработки принят проектным офисом."
                    if status == "resolved"
                    else "Основание отклонения зафиксировано в карточке."
                    if status == "rejected"
                    else ""
                ),
            )

    if Remark.query.first() is not None:
        ensure_status_coverage()
        if created:
            db.session.commit()
        return

    for index, approval in enumerate(ProjectApproval.query.order_by(ProjectApproval.id).all()):
        if not approval.comment:
            continue
        project = approval.project
        initiative = project.initiative if project else None
        author = role_users.get(approval.approval_type) or role_users.get("project_office")
        assignee = role_users.get("project_manager") or role_users.get("project_office")
        status = "resolved" if approval.status == "approved" else status_cycle[index % len(status_cycle)]
        due_shift = due_cycle[index % len(due_cycle)]
        if status == "overdue":
            due_shift = -abs(due_shift or 3)
        add_remark(
            entity_type="project",
            entity_id=project.id,
            project=project,
            initiative=initiative,
            output_type="opening",
            output_id=project.id,
            section_key=approval.approval_type,
            author=author,
            assignee=assignee,
            text=approval.comment,
            status=status,
            due_shift=due_shift,
            resolution="Отработано в составе пакета согласования." if status == "resolved" else "",
        )

    for decision in CommitteeDecision.query.filter(
        CommitteeDecision.status.in_(["rework", "rejected"])
    ).order_by(CommitteeDecision.id).all():
        project = None
        initiative = None
        output_type = None
        output_id = decision.entity_id
        if decision.entity_type == "project":
            project = Project.query.get(decision.entity_id)
            initiative = project.initiative if project else None
            output_type = "opening"
        elif decision.entity_type == "change_request":
            change = ChangeRequest.query.get(decision.entity_id)
            project = change.project if change else None
            initiative = project.initiative if project else None
            output_type = "change"
        elif decision.entity_type == "closure":
            closure = ProjectClosure.query.get(decision.entity_id)
            project = closure.project if closure else None
            initiative = project.initiative if project else None
            output_type = "closure"
        elif decision.entity_type == "initiative":
            initiative = Initiative.query.get(decision.entity_id)
            output_type = "initiative"

        if not (project or initiative):
            continue
        add_remark(
            entity_type=decision.entity_type,
            entity_id=decision.entity_id,
            project=project,
            initiative=initiative,
            output_type=output_type,
            output_id=output_id,
            section_key="committee",
            author=role_users.get("project_office"),
            assignee=role_users.get("project_manager"),
            text=decision.summary or "Коллегиальный орган вернул материалы на доработку.",
            status="in_progress" if decision.status == "rework" else "rejected",
            due_shift=4,
        )

    if created:
        db.session.commit()
