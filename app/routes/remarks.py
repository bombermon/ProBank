from datetime import date

from flask import Blueprint, flash, redirect, request, url_for

from ..extensions import db
from ..forms import RemarkForm, RemarkStatusForm
from ..models import Remark, User
from ..services.current_user import get_current_user
from ..utils import get_entity_output, log_audit, normalize_output_type

bp = Blueprint("remarks", __name__)


def _int_or_none(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_return_url(value):
    if value and value.startswith("/") and not value.startswith("//"):
        return value
    if request.referrer:
        return request.referrer
    return url_for("main.dashboard")


def _fill_user_choices(form, current_user=None):
    users = User.query.order_by(User.full_name).all()
    choices = [("", "Не указан")]
    choices.extend((user.id, user.full_name) for user in users)

    if hasattr(form, "author_user_id"):
        form.author_user_id.choices = choices
        if form.author_user_id.data is None and current_user is not None:
            form.author_user_id.data = current_user.id

    if hasattr(form, "assignee_user_id"):
        form.assignee_user_id.choices = choices


@bp.route("/", methods=["POST"])
def create():
    current_user = get_current_user()
    form = RemarkForm()
    _fill_user_choices(form, current_user)
    return_url = _safe_return_url(form.return_url.data or request.form.get("return_url"))

    if form.validate_on_submit():
        entity_type = (form.related_entity_type.data or "").strip()
        entity_id = _int_or_none(form.related_entity_id.data)
        project_id = _int_or_none(form.project_id.data)
        initiative_id = _int_or_none(form.initiative_id.data)
        related_output_type = normalize_output_type(form.related_output_type.data)
        related_output_id = _int_or_none(form.related_output_id.data)
        output_id = _int_or_none(form.output_id.data)

        if not output_id and related_output_type and related_output_id:
            output = get_entity_output(entity_type, entity_id, related_output_type)
            output_id = output.id if output else None

        remark = Remark(
            related_entity_type=entity_type,
            related_entity_id=entity_id,
            project_id=project_id,
            initiative_id=initiative_id,
            output_id=output_id,
            related_output_type=related_output_type or None,
            related_output_id=related_output_id,
            document_id=_int_or_none(form.document_id.data),
            section_key=(form.section_key.data or "general").strip()[:64] or "general",
            author_user_id=form.author_user_id.data or (current_user.id if current_user else None),
            assignee_user_id=form.assignee_user_id.data,
            text=form.text.data.strip(),
            status=form.status.data,
            due_date=form.due_date.data,
            resolution_comment=form.resolution_comment.data or "",
        )
        db.session.add(remark)
        db.session.flush()
        log_audit(
            "remark",
            remark.id,
            "created",
            f"Создано замечание по {entity_type}:{entity_id}.",
            actor=current_user.full_name if current_user else "system",
        )
        db.session.commit()
        flash("Замечание добавлено.", "success")
    else:
        flash("Не удалось добавить замечание. Проверьте обязательные поля.", "error")

    return redirect(return_url)


@bp.route("/<int:remark_id>/status", methods=["POST"])
def update_status(remark_id):
    current_user = get_current_user()
    remark = Remark.query.get_or_404(remark_id)
    form = RemarkStatusForm()
    _fill_user_choices(form, current_user)
    return_url = _safe_return_url(form.return_url.data or request.form.get("return_url"))

    if form.validate_on_submit():
        remark.status = form.status.data
        remark.assignee_user_id = form.assignee_user_id.data
        remark.due_date = form.due_date.data
        remark.resolution_comment = form.resolution_comment.data or ""
        if remark.status in {"new", "in_progress"} and remark.due_date and remark.due_date < date.today():
            remark.status = "overdue"
        log_audit(
            "remark",
            remark.id,
            "status_updated",
            f"Статус замечания изменен на {remark.status}.",
            actor=current_user.full_name if current_user else "system",
        )
        db.session.commit()
        flash("Статус замечания обновлен.", "success")
    else:
        flash("Не удалось обновить замечание.", "error")

    return redirect(return_url)
