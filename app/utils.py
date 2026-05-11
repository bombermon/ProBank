from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from flask import current_app
from werkzeug.utils import secure_filename

from .extensions import db
from .lookups import APPROVAL_TYPE_CHOICES, DOCUMENT_TYPE_LABELS, OUTPUT_TYPE_LABELS


OUTPUT_TYPE_ALIASES = {
    "project_open": "opening",
    "change_request": "change",
}


DOCUMENT_TYPE_BY_GROUP = {
    "project_opening": "opening",
    "budget": "budget_material",
    "resources": "resource_plan",
    "effects": "effect_calculation",
    "payback": "payoff_calculation",
    "validation": "other",
}


SECTION_LABELS = {
    "general": "Общие материалы",
    "summary": "Основные сведения",
    "finance": "Финансы",
    "resources": "Ресурсы",
    "risks": "Риски",
    "schedule": "Календарный план",
    "documents": "Документы и выходы",
    "files": "Файлы",
    "committee": "Коллегиальный орган",
    "closure": "Закрытие",
    "change": "Изменение",
}


def normalize_output_type(value):
    value = (value or "").strip()
    return OUTPUT_TYPE_ALIASES.get(value, value)


def infer_document_type(entity_type, group_key=None, related_output_type=None):
    output_type = normalize_output_type(related_output_type)
    if output_type in DOCUMENT_TYPE_LABELS:
        return output_type
    group_key = (group_key or "").strip()
    if group_key in DOCUMENT_TYPE_BY_GROUP:
        return DOCUMENT_TYPE_BY_GROUP[group_key]
    if entity_type == "project":
        return "opening"
    if entity_type == "change_request":
        return "change"
    if entity_type == "closure":
        return "closure"
    return "other"


def section_label(section_key):
    key = (section_key or "general").strip() or "general"
    return SECTION_LABELS.get(key, key.replace("_", " ").title())


def fill_remark_user_choices(form, current_user=None):
    from .models import User

    choices = [("", "Не указан")]
    choices.extend((user.id, user.full_name) for user in User.query.order_by(User.full_name).all())
    if hasattr(form, "author_user_id"):
        form.author_user_id.choices = choices
        if form.author_user_id.data is None and current_user is not None:
            form.author_user_id.data = current_user.id
    if hasattr(form, "assignee_user_id"):
        form.assignee_user_id.choices = choices


def prepare_remark_form(
    form,
    *,
    entity_type,
    entity_id,
    project_id=None,
    initiative_id=None,
    output_id=None,
    related_output_type=None,
    related_output_id=None,
    document_id=None,
    section_key="general",
    return_url="",
    current_user=None,
):
    fill_remark_user_choices(form, current_user)
    form.related_entity_type.data = entity_type
    form.related_entity_id.data = str(entity_id)
    form.project_id.data = str(project_id or "")
    form.initiative_id.data = str(initiative_id or "")
    form.output_id.data = str(output_id or "")
    form.related_output_type.data = normalize_output_type(related_output_type) if related_output_type else ""
    form.related_output_id.data = str(related_output_id or "")
    form.document_id.data = str(document_id or "")
    form.section_key.data = section_key
    form.status.data = "new"
    form.return_url.data = return_url
    if current_user is not None:
        form.author_user_id.data = current_user.id
    return form


def prepare_remark_status_form(form, remark, *, return_url="", current_user=None):
    fill_remark_user_choices(form, current_user)
    form.status.data = remark_effective_status(remark)
    form.assignee_user_id.data = remark.assignee_user_id
    form.due_date.data = remark.due_date
    form.resolution_comment.data = remark.resolution_comment or ""
    form.return_url.data = return_url
    return form


def prepare_document_upload_form(form, *, document_type="other", status="draft", version="v1", title=""):
    form.document_type.data = document_type or "other"
    form.status.data = status or "draft"
    form.version.data = version or "v1"
    form.title.data = title or ""
    return form


def next_task_key(project) -> str:
    from .models import Task

    prefix = f"{project.code}-"
    keys = Task.query.filter_by(project_id=project.id).with_entities(Task.key).all()
    nums = []
    for (key,) in keys:
        if key.startswith(prefix):
            try:
                nums.append(int(key.split("-")[-1]))
            except ValueError:
                continue
    return f"{project.code}-{max(nums, default=0) + 1}"


def next_change_code(project) -> str:
    from .models import ChangeRequest

    prefix = f"CHG-{project.code}-"
    codes = (
        ChangeRequest.query.filter_by(project_id=project.id)
        .with_entities(ChangeRequest.code)
        .all()
    )
    nums = []
    for (code,) in codes:
        if code.startswith(prefix):
            try:
                nums.append(int(code.split("-")[-1]))
            except ValueError:
                continue
    return f"{prefix}{max(nums, default=0) + 1}"


def ensure_project_approvals(project):
    from .models import ProjectApproval

    existing = {item.approval_type for item in project.approvals}
    created = False
    for approval_type, _label in APPROVAL_TYPE_CHOICES:
        if approval_type not in existing:
            db.session.add(
                ProjectApproval(
                    project_id=project.id,
                    approval_type=approval_type,
                    status="pending",
                )
            )
            created = True
    if created:
        db.session.commit()


def create_project_version(project, version_type="update", change_request_id=None):
    from .models import ProjectVersion

    current_max = (
        db.session.query(db.func.max(ProjectVersion.version_number))
        .filter_by(project_id=project.id)
        .scalar()
        or 0
    )
    version = ProjectVersion(
        project_id=project.id,
        change_request_id=change_request_id,
        version_number=current_max + 1,
        version_type=version_type,
        budget_amount=project.budget_amount,
        start_date=project.start_date,
        end_date=project.end_date,
        expected_effect=project.expected_effect or "",
        risk_summary=project.risk_summary or "",
        scope_summary=project.scope_summary or "",
    )
    db.session.add(version)
    return version


def log_audit(entity_type, entity_id, action, details="", actor="system"):
    from .models import AuditLog

    db.session.add(
        AuditLog(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor=actor,
            details=details,
        )
    )


def get_entity_attachments(entity_type, entity_id, group_key=None):
    from .models import DocumentAttachment

    query = DocumentAttachment.query.filter_by(entity_type=entity_type, entity_id=entity_id)
    if group_key is not None:
        query = query.filter_by(group_key=group_key)
    return query.order_by(DocumentAttachment.uploaded_at.desc()).all()


def get_or_create_management_output(
    output_type,
    related_entity_type,
    related_entity_id,
    *,
    project_id=None,
    initiative_id=None,
    title=None,
    status="draft",
    committee_decision_id=None,
    created_by="system",
):
    from .models import ManagementOutput

    output_type = normalize_output_type(output_type)
    output = ManagementOutput.query.filter_by(
        output_type=output_type,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
    ).first()
    if output is not None:
        changed = False
        if project_id and output.project_id != project_id:
            output.project_id = project_id
            changed = True
        if initiative_id and output.initiative_id != initiative_id:
            output.initiative_id = initiative_id
            changed = True
        if committee_decision_id and output.committee_decision_id != committee_decision_id:
            output.committee_decision_id = committee_decision_id
            changed = True
        if status and output.status != status:
            output.status = status
            changed = True
        if title and output.title != title:
            output.title = title
            changed = True
        if changed:
            db.session.flush()
        return output

    output = ManagementOutput(
        output_type=output_type,
        related_entity_type=related_entity_type,
        related_entity_id=related_entity_id,
        project_id=project_id,
        initiative_id=initiative_id,
        committee_decision_id=committee_decision_id,
        title=title or OUTPUT_TYPE_LABELS.get(output_type, output_type),
        status=status or "draft",
        created_by=created_by,
    )
    db.session.add(output)
    db.session.flush()
    return output


def get_entity_output(entity_type, entity_id, output_type=None):
    from .models import ManagementOutput

    query = ManagementOutput.query.filter_by(
        related_entity_type=entity_type,
        related_entity_id=entity_id,
    )
    if output_type:
        query = query.filter_by(output_type=normalize_output_type(output_type))
    return query.order_by(ManagementOutput.updated_at.desc(), ManagementOutput.id.desc()).first()


def create_document_record_for_attachment(
    attachment,
    *,
    document_type=None,
    status=None,
    version=None,
    title=None,
    project_id=None,
    initiative_id=None,
    related_output_type=None,
    related_output_id=None,
    output=None,
    created_by=None,
):
    from .models import DocumentRecord

    document_type = document_type or attachment.document_type or infer_document_type(
        attachment.entity_type,
        attachment.group_key,
        related_output_type or attachment.related_output_type,
    )
    related_output_type = normalize_output_type(related_output_type or attachment.related_output_type)
    related_output_id = related_output_id or attachment.related_output_id

    if output is None and related_output_type and related_output_id:
        output = get_or_create_management_output(
            related_output_type,
            attachment.entity_type,
            attachment.entity_id,
            project_id=project_id,
            initiative_id=initiative_id,
            title=OUTPUT_TYPE_LABELS.get(related_output_type, related_output_type),
            status=status or attachment.document_status or "draft",
            created_by=created_by or attachment.uploaded_by or "system",
        )

    title = (title or attachment.title or attachment.original_name or "Документ").strip()
    record = DocumentRecord(
        document_type=document_type,
        related_entity_type=attachment.entity_type,
        related_entity_id=attachment.entity_id,
        project_id=project_id,
        initiative_id=initiative_id,
        output_id=output.id if output else None,
        related_output_type=related_output_type or None,
        related_output_id=related_output_id,
        attachment_id=attachment.id,
        title=title[:255],
        status=status or attachment.document_status or "draft",
        version=(version or attachment.version or "v1")[:32],
        created_by=created_by or attachment.uploaded_by or "system",
        created_at=attachment.uploaded_at,
        updated_at=attachment.uploaded_at,
    )
    db.session.add(record)
    db.session.flush()
    return record


def ensure_document_record_for_attachment(attachment, **kwargs):
    from .models import DocumentRecord

    existing = DocumentRecord.query.filter_by(attachment_id=attachment.id).first()
    if existing is not None:
        return existing
    return create_document_record_for_attachment(attachment, **kwargs)


def get_entity_documents(entity_type, entity_id, output_type=None, output_id=None):
    from .models import DocumentRecord

    query = DocumentRecord.query.filter_by(
        related_entity_type=entity_type,
        related_entity_id=entity_id,
    )
    if output_type:
        query = query.filter_by(related_output_type=normalize_output_type(output_type))
    if output_id:
        query = query.filter_by(related_output_id=output_id)
    return query.order_by(DocumentRecord.updated_at.desc(), DocumentRecord.id.desc()).all()


def get_output_documents(output_type, output_id):
    from .models import DocumentRecord

    return (
        DocumentRecord.query.filter_by(
            related_output_type=normalize_output_type(output_type),
            related_output_id=output_id,
        )
        .order_by(DocumentRecord.updated_at.desc(), DocumentRecord.id.desc())
        .all()
    )


def remark_effective_status(remark):
    if (
        remark.status in {"new", "in_progress"}
        and remark.due_date
        and remark.due_date < date.today()
    ):
        return "overdue"
    return remark.status or "new"


def get_entity_remarks(entity_type, entity_id, *, include_project_scope=False):
    from .models import Remark

    query = Remark.query.filter_by(related_entity_type=entity_type, related_entity_id=entity_id)
    if include_project_scope and entity_type == "project":
        query = Remark.query.filter(
            (Remark.related_entity_type == "project") & (Remark.related_entity_id == entity_id)
            | (Remark.project_id == entity_id)
        )
    return query.order_by(Remark.updated_at.desc(), Remark.id.desc()).all()


def get_output_remarks(output_type, output_id):
    from .models import Remark

    return (
        Remark.query.filter_by(
            related_output_type=normalize_output_type(output_type),
            related_output_id=output_id,
        )
        .order_by(Remark.updated_at.desc(), Remark.id.desc())
        .all()
    )


def get_entity_audit(entity_type, entity_id, limit=20):
    from .models import AuditLog

    return (
        AuditLog.query.filter_by(entity_type=entity_type, entity_id=entity_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )


def save_attachment(
    file_storage,
    entity_type,
    entity_id,
    uploaded_by="system",
    group_key=None,
    document_type=None,
    document_status="draft",
    version="v1",
    title=None,
    related_output_type=None,
    related_output_id=None,
    project_id=None,
    initiative_id=None,
):
    from .models import DocumentAttachment

    if not file_storage or not getattr(file_storage, "filename", ""):
        return None

    upload_root = Path(current_app.config["UPLOAD_DIR"])
    target_dir = upload_root / entity_type / str(entity_id)
    target_dir.mkdir(parents=True, exist_ok=True)

    original_name = secure_filename(file_storage.filename)
    stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    stored_name = f"{stamp}-{uuid4().hex[:10]}-{original_name}"
    file_storage.save(target_dir / stored_name)

    related_output_type = normalize_output_type(related_output_type)
    document_type = document_type or infer_document_type(entity_type, group_key, related_output_type)
    attachment = DocumentAttachment(
        entity_type=entity_type,
        entity_id=entity_id,
        group_key=(group_key or "").strip()[:64] or None,
        document_type=document_type,
        document_status=(document_status or "draft")[:32],
        version=(version or "v1")[:32],
        title=(title or original_name)[:255],
        related_output_type=related_output_type or None,
        related_output_id=related_output_id,
        original_name=original_name,
        stored_name=stored_name,
        uploaded_by=uploaded_by,
    )
    db.session.add(attachment)
    db.session.flush()
    create_document_record_for_attachment(
        attachment,
        document_type=document_type,
        status=document_status,
        version=version,
        title=title,
        project_id=project_id,
        initiative_id=initiative_id,
        related_output_type=related_output_type,
        related_output_id=related_output_id,
        created_by=uploaded_by,
    )
    return attachment


def attachment_path(attachment):
    upload_root = Path(current_app.config["UPLOAD_DIR"])
    return upload_root / attachment.entity_type / str(attachment.entity_id) / attachment.stored_name


def serialize_project(project):
    return {
        "id": project.id,
        "initiative_id": project.initiative_id,
        "code": project.code,
        "name": project.name,
        "status": project.status,
        "budget_amount": float(project.budget_amount or 0),
        "currency": project.currency,
        "department": project.department,
        "start_date": project.start_date.isoformat() if project.start_date else None,
        "end_date": project.end_date.isoformat() if project.end_date else None,
        "risk_level": project.risk_level,
        "expected_effect": project.expected_effect or "",
        "risk_summary": project.risk_summary or "",
        "scope_summary": project.scope_summary or "",
    }


def serialize_initiative(initiative):
    return {
        "id": initiative.id,
        "code": initiative.code,
        "name": initiative.name,
        "status": initiative.status,
        "priority": initiative.priority,
        "expected_budget": float(initiative.expected_budget or 0),
        "currency": initiative.currency,
        "target_start_date": initiative.target_start_date.isoformat()
        if initiative.target_start_date
        else None,
        "target_end_date": initiative.target_end_date.isoformat()
        if initiative.target_end_date
        else None,
        "expected_effect": initiative.expected_effect or "",
    }


def serialize_change_request(change_request):
    return {
        "id": change_request.id,
        "project_id": change_request.project_id,
        "code": change_request.code,
        "title": change_request.title,
        "status": change_request.status,
        "new_budget_amount": float(change_request.new_budget_amount or 0),
        "new_start_date": change_request.new_start_date.isoformat()
        if change_request.new_start_date
        else None,
        "new_end_date": change_request.new_end_date.isoformat()
        if change_request.new_end_date
        else None,
    }


def serialize_closure(closure):
    return {
        "id": closure.id,
        "project_id": closure.project_id,
        "status": closure.status,
        "actual_budget_amount": float(closure.actual_budget_amount or 0),
        "actual_start_date": closure.actual_start_date.isoformat()
        if closure.actual_start_date
        else None,
        "actual_end_date": closure.actual_end_date.isoformat()
        if closure.actual_end_date
        else None,
        "actual_effect": closure.actual_effect or "",
    }
