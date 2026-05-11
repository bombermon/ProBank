from __future__ import annotations

from flask import has_request_context, request, session

from ..lookups import ROLE_LABELS
from ..models import User

SESSION_KEY = "probank_current_user_id"
PREFERRED_ROLES = ("project_office", "project_manager", "finance", "business", "administrator")


def get_current_user() -> User | None:
    if not has_request_context():
        return None

    user_id = session.get(SESSION_KEY)
    if user_id:
        user = User.query.get(user_id)
        if user is not None:
            return user

    user = default_current_user()
    if user is not None:
        session[SESSION_KEY] = user.id
        session.modified = True
    return user


def set_current_user(user_id: int | str | None) -> User | None:
    if not has_request_context():
        return None
    try:
        parsed_id = int(user_id)
    except (TypeError, ValueError):
        return None

    user = User.query.get(parsed_id)
    if user is None:
        return None

    session[SESSION_KEY] = user.id
    session.modified = True
    return user


def default_current_user() -> User | None:
    for role in PREFERRED_ROLES:
        user = User.query.filter_by(role=role).order_by(User.full_name).first()
        if user is not None:
            return user
    return User.query.order_by(User.full_name).first()


def current_user_options() -> list[dict[str, str]]:
    return [
        {
            "value": str(user.id),
            "label": user.full_name,
            "note": ROLE_LABELS.get(user.role, user.role),
        }
        for user in User.query.order_by(User.full_name).all()
    ]


def current_user_return_url(default: str = "/") -> str:
    if not has_request_context():
        return default
    return request.form.get("next") or request.referrer or default


def user_display(user: User | None) -> dict[str, str]:
    if user is None:
        return {
            "full_name": "Пользователь не выбран",
            "email": "",
            "role": "",
            "role_label": "Роль не назначена",
            "employee_number": "не указан",
            "department": "не указано",
            "position": "не указана",
            "status": "inactive",
            "status_label": "Не активен",
        }

    status = user.status or "active"
    return {
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "employee_number": user.employee_number or f"PB-{user.id:05d}",
        "department": user.department or department_for_role(user.role),
        "position": user.position or position_for_role(user.role),
        "status": status,
        "status_label": "Активен" if status == "active" else "Не активен",
    }


def department_for_role(role: str | None) -> str:
    return {
        "project_manager": "Проектный офис",
        "project_office": "Проектный офис",
        "finance": "Финансовый департамент",
        "business": "Бизнес-блок",
        "it_manager": "ИТ-блок",
        "administrator": "Администрирование системы",
        "participant": "Проектная команда",
    }.get(role or "", "Банк")


def position_for_role(role: str | None) -> str:
    return {
        "project_manager": "Руководитель проекта",
        "project_office": "Куратор проектного офиса",
        "finance": "Финансовый контролер",
        "business": "Бизнес-владелец",
        "it_manager": "ИТ-менеджер",
        "administrator": "Администратор системы",
        "participant": "Участник проекта",
    }.get(role or "", "Сотрудник")
