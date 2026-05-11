from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..forms import DocumentUploadForm, TaskCommentForm, TaskForm
from ..models import Project, Task, TaskComment, User
from ..services.task_queue import build_task_queue
from ..services.current_user import get_current_user
from ..utils import get_entity_attachments, log_audit, next_task_key, save_attachment

bp = Blueprint("tasks", __name__)


def _fill_assignee_choices(form: TaskForm):
    users = User.query.order_by(User.full_name).all()
    form.assignee_id.choices = [(None, "Не назначен")] + [
        (user.id, f"{user.full_name} ({user.email})") for user in users
    ]


@bp.route("/")
def index():
    return render_template("tasks/index.html", queue=build_task_queue(request.args, current_user=get_current_user()))


@bp.route("/project/<int:project_id>/new", methods=["GET", "POST"])
def new(project_id):
    project = Project.query.get_or_404(project_id)
    form = TaskForm()
    _fill_assignee_choices(form)
    if form.validate_on_submit():
        task = Task(
            project_id=project.id,
            key=next_task_key(project),
            title=form.title.data.strip(),
            description=form.description.data or "",
            type_=form.type_.data,
            status=form.status.data,
            priority=form.priority.data,
            assignee_id=form.assignee_id.data,
            story_points=form.story_points.data,
            estimated_cost=form.estimated_cost.data,
            start_date=form.start_date.data,
            due_date=form.due_date.data,
        )
        db.session.add(task)
        db.session.commit()
        flash("Задача создана.", "success")
        return redirect(url_for("tasks.detail", task_id=task.id))
    return render_template(
        "tasks/form.html",
        form=form,
        project=project,
        title=f"Новая задача в {project.code}",
    )


@bp.route("/<int:task_id>")
def detail(task_id):
    task = Task.query.get_or_404(task_id)
    subtasks = Task.query.filter_by(parent_task_id=task.id).order_by(Task.id).all()
    team_users = [
        {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
        }
        for user in User.query.order_by(User.full_name).all()
    ]
    validation_steps = [
        {
            "title": "Работа по задаче",
            "state": "done" if task.status in ("review", "done") else "current",
            "note": "Исполнитель ведет работу и собирает подтверждающие материалы.",
        },
        {
            "title": "Валидация контрольной точки",
            "state": "done"
            if task.status == "done"
            else ("current" if task.status == "review" else "pending"),
            "note": "Результат проверяется и подтверждается ответственным контуром.",
        },
        {
            "title": "Подтверждено",
            "state": "done" if task.status == "done" else "pending",
            "note": "Контрольная точка подтверждена, задача может считаться закрытой.",
        },
    ]
    comments = (
        TaskComment.query.filter_by(task_id=task.id)
        .order_by(TaskComment.created_at.desc())
        .all()
    )
    attachments = get_entity_attachments("task", task.id)
    is_overdue = bool(task.due_date and task.due_date < date.today() and task.status != "done")
    return render_template(
        "tasks/detail.html",
        task=task,
        subtasks=subtasks,
        team_users=team_users,
        validation_steps=validation_steps,
        comments=comments,
        attachments=attachments,
        comment_form=TaskCommentForm(),
        upload_form=DocumentUploadForm(),
        is_overdue=is_overdue,
    )


@bp.route("/<int:task_id>/edit", methods=["GET", "POST"])
def edit(task_id):
    task = Task.query.get_or_404(task_id)
    project = task.project
    form = TaskForm(obj=task)
    form.type_.data = task.type_
    _fill_assignee_choices(form)
    if form.validate_on_submit():
        task.title = form.title.data.strip()
        task.description = form.description.data or ""
        task.type_ = form.type_.data
        task.status = form.status.data
        task.priority = form.priority.data
        task.assignee_id = form.assignee_id.data
        task.story_points = form.story_points.data
        task.estimated_cost = form.estimated_cost.data
        task.start_date = form.start_date.data
        task.due_date = form.due_date.data
        db.session.commit()
        flash("Задача обновлена.", "success")
        return redirect(url_for("tasks.detail", task_id=task.id))
    return render_template(
        "tasks/form.html",
        form=form,
        project=project,
        title=f"{task.key} - редактирование",
    )


@bp.route("/<int:task_id>/comments", methods=["POST"])
def add_comment(task_id):
    task = Task.query.get_or_404(task_id)
    form = TaskCommentForm()
    if form.validate_on_submit():
        comment = TaskComment(
            task_id=task.id,
            author_name=task.assignee.full_name if task.assignee else "Сотрудник ProBank",
            body=form.body.data.strip(),
        )
        db.session.add(comment)
        log_audit("task", task.id, "comment_added", "Добавлен комментарий по контрольной точке.")
        db.session.commit()
        flash("Комментарий добавлен.", "success")
    else:
        flash("Введите текст комментария.", "error")
    return redirect(url_for("tasks.detail", task_id=task.id))


@bp.route("/<int:task_id>/upload", methods=["POST"])
def upload_document(task_id):
    task = Task.query.get_or_404(task_id)
    form = DocumentUploadForm()
    if form.validate_on_submit() and form.file.data:
        save_attachment(form.file.data, "task", task.id, group_key="validation")
        log_audit("task", task.id, "attachment_uploaded", "Загружен файл по контрольной точке.")
        db.session.commit()
        flash("Файл прикреплен к задаче.", "success")
    else:
        flash("Выберите файл для загрузки.", "error")
    return redirect(url_for("tasks.detail", task_id=task.id))


@bp.route("/<int:task_id>/submit-validation", methods=["POST"])
def submit_validation(task_id):
    task = Task.query.get_or_404(task_id)
    if task.status == "done":
        flash("Задача уже подтверждена.", "success")
    elif task.status == "review":
        flash("Задача уже находится на валидации.", "success")
    else:
        task.status = "review"
        log_audit("task", task.id, "validation_submitted", "Задача отправлена на подтверждение.")
        db.session.commit()
        flash("Задача отправлена на подтверждение.", "success")
    return redirect(url_for("tasks.detail", task_id=task.id))
