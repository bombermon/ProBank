from decimal import Decimal

from flask_wtf import FlaskForm
from flask_wtf.file import FileField
from wtforms import (
    DateField,
    DecimalField,
    HiddenField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Email, NumberRange, Optional, ValidationError

from .lookups import (
    APPROVAL_STATUS_CHOICES,
    APPROVAL_TYPE_CHOICES,
    ASSIGNMENT_STATUS_CHOICES,
    CHANGE_STATUS_CHOICES,
    CLOSURE_STATUS_CHOICES,
    DECISION_STATUS_CHOICES,
    DECISION_TYPE_CHOICES,
    DOCUMENT_STATUS_CHOICES,
    DOCUMENT_TYPE_CHOICES,
    INITIATIVE_PRIORITY_CHOICES,
    INITIATIVE_STATUS_CHOICES,
    OUTPUT_TYPE_LABELS,
    PRIORITY_CHOICES,
    PROJECT_STATUS_CHOICES,
    REMARK_STATUS_CHOICES,
    RISK_LEVEL_CHOICES,
    RISK_STATUS_CHOICES,
    ROLE_CHOICES,
    TASK_STATUS_CHOICES,
)


def _coerce_optional_int(value):
    if value in (None, ""):
        return None
    return int(value)


class InitiativeForm(FlaskForm):
    code = StringField("Код инициативы", validators=[DataRequired()])
    name = StringField("Наименование", validators=[DataRequired()])
    description = TextAreaField("Описание", validators=[Optional()])
    sponsor_name = StringField("Спонсор / куратор", validators=[Optional()])
    business_owner = StringField("Заказчик / бизнес-владелец", validators=[Optional()])
    expected_budget = DecimalField(
        "Ожидаемый бюджет",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0"))],
    )
    currency = StringField("Валюта", default="RUB", validators=[DataRequired()])
    expected_effect = TextAreaField("Ожидаемый эффект", validators=[Optional()])
    target_start_date = DateField("Плановая дата старта", validators=[Optional()])
    target_end_date = DateField("Плановая дата завершения", validators=[Optional()])
    status = SelectField(
        "Статус инициативы",
        choices=INITIATIVE_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    priority = SelectField(
        "Приоритет",
        choices=INITIATIVE_PRIORITY_CHOICES,
        validators=[DataRequired()],
    )
    submit = SubmitField("Сохранить")

    def validate_code(self, field):
        field.data = (field.data or "").strip().upper().replace(" ", "_")
        if not field.data:
            raise ValidationError("Укажите код инициативы")


class ProjectForm(FlaskForm):
    initiative_id = SelectField(
        "Инициатива-основание",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    code = StringField("Код проекта", validators=[DataRequired()])
    name = StringField("Наименование", validators=[DataRequired()])
    description = TextAreaField("Описание", validators=[Optional()])
    expected_effect = TextAreaField("Ожидаемый эффект", validators=[Optional()])
    risk_summary = TextAreaField("Ключевые риски", validators=[Optional()])
    scope_summary = TextAreaField("Состав работ", validators=[Optional()])
    budget_amount = DecimalField(
        "Бюджет",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0"))],
    )
    currency = StringField("Валюта", default="RUB", validators=[DataRequired()])
    cost_center = StringField("ЦФО", validators=[Optional()])
    department = StringField("Подразделение", validators=[Optional()])
    start_date = DateField("Дата начала", validators=[Optional()])
    end_date = DateField("Дата завершения", validators=[Optional()])
    status = SelectField(
        "Статус проекта",
        choices=PROJECT_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    risk_level = SelectField(
        "Интегральный уровень риска",
        choices=RISK_LEVEL_CHOICES,
        validators=[DataRequired()],
    )
    submit = SubmitField("Сохранить")

    def validate_code(self, field):
        field.data = (field.data or "").strip().upper().replace(" ", "_")
        if not field.data:
            raise ValidationError("Укажите код проекта")


class ApprovalForm(FlaskForm):
    approval_type = SelectField(
        "Контур согласования",
        choices=APPROVAL_TYPE_CHOICES,
        validators=[DataRequired()],
    )
    status = SelectField(
        "Статус согласования",
        choices=APPROVAL_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    reviewer_name = StringField("Ответственный", validators=[Optional()])
    comment = TextAreaField("Замечания / комментарии", validators=[Optional()])
    submit = SubmitField("Сохранить")


class CommitteeDecisionForm(FlaskForm):
    decision_type = SelectField(
        "Тип решения",
        choices=DECISION_TYPE_CHOICES,
        validators=[DataRequired()],
    )
    committee_name = StringField("Коллегиальный орган", validators=[Optional()])
    protocol_number = StringField("Протокол / номер решения", validators=[Optional()])
    meeting_date = DateField("Дата заседания", validators=[Optional()])
    status = SelectField(
        "Результат",
        choices=DECISION_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    summary = TextAreaField("Суть решения", validators=[Optional()])
    submit = SubmitField("Зафиксировать решение")


class CommitteeAssignmentForm(FlaskForm):
    title = StringField("Заголовок поручения", validators=[DataRequired()])
    description = TextAreaField("Текст поручения", validators=[Optional()])
    assignee_user_id = SelectField(
        "Ответственный сотрудник",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    assignee_role = SelectField(
        "Роль ответственного",
        choices=[("", "Не указана")] + ROLE_CHOICES,
        validators=[Optional()],
    )
    due_date = DateField("Срок исполнения", validators=[Optional()])
    status = SelectField(
        "Статус исполнения",
        choices=ASSIGNMENT_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    priority = SelectField(
        "Приоритет",
        choices=PRIORITY_CHOICES,
        validators=[DataRequired()],
    )
    resolution_note = TextAreaField("Комментарий / отметка об исполнении", validators=[Optional()])
    related_output_type = SelectField(
        "Связанный выход",
        choices=[("", "Не указан")] + list(OUTPUT_TYPE_LABELS.items()),
        validators=[Optional()],
    )
    submit = SubmitField("Сохранить поручение")


class CommitteeAssignmentStatusForm(FlaskForm):
    status = SelectField(
        "Статус исполнения",
        choices=ASSIGNMENT_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    resolution_note = TextAreaField("Комментарий / резолюция", validators=[Optional()])
    submit = SubmitField("Обновить статус")


class ChangeRequestForm(FlaskForm):
    title = StringField("Наименование изменения", validators=[DataRequired()])
    description = TextAreaField("Обоснование изменения", validators=[Optional()])
    status = SelectField(
        "Статус",
        choices=CHANGE_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    new_budget_amount = DecimalField(
        "Новый бюджет",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0"))],
    )
    new_start_date = DateField("Новая дата начала", validators=[Optional()])
    new_end_date = DateField("Новая дата завершения", validators=[Optional()])
    new_effect = TextAreaField("Новый эффект", validators=[Optional()])
    new_risk_summary = TextAreaField("Новые риски", validators=[Optional()])
    new_scope_summary = TextAreaField("Новый состав работ", validators=[Optional()])
    submit = SubmitField("Сохранить")


class ProjectClosureForm(FlaskForm):
    status = SelectField(
        "Статус закрытия",
        choices=CLOSURE_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    actual_start_date = DateField("Факт старта", validators=[Optional()])
    actual_end_date = DateField("Факт завершения", validators=[Optional()])
    actual_budget_amount = DecimalField(
        "Фактический бюджет",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0"))],
    )
    actual_effect = TextAreaField("Фактический эффект", validators=[Optional()])
    result_summary = TextAreaField("Итоговый результат", validators=[Optional()])
    lessons_learned = TextAreaField("Выводы и lessons learned", validators=[Optional()])
    submit = SubmitField("Сохранить")


class ProjectRiskForm(FlaskForm):
    title = StringField("Риск", validators=[DataRequired()])
    description = TextAreaField("Описание риска", validators=[Optional()])
    probability = SelectField(
        "Вероятность",
        choices=RISK_LEVEL_CHOICES,
        validators=[DataRequired()],
    )
    impact = SelectField(
        "Влияние",
        choices=RISK_LEVEL_CHOICES,
        validators=[DataRequired()],
    )
    status = SelectField(
        "Статус",
        choices=RISK_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    mitigation_plan = TextAreaField("Меры реагирования", validators=[Optional()])
    owner_name = StringField("Владелец риска", validators=[Optional()])
    submit = SubmitField("Добавить риск")


class BudgetLineForm(FlaskForm):
    category = StringField("Статья бюджета", validators=[DataRequired()])
    description = TextAreaField("Комментарий", validators=[Optional()])
    amount = DecimalField(
        "Сумма",
        places=2,
        validators=[DataRequired(), NumberRange(min=Decimal("0"))],
    )
    submit = SubmitField("Добавить статью")


class EffectMetricForm(FlaskForm):
    metric_name = StringField("Показатель эффекта", validators=[DataRequired()])
    baseline_value = StringField("База", validators=[Optional()])
    target_value = StringField("План", validators=[Optional()])
    actual_value = StringField("Факт", validators=[Optional()])
    unit = StringField("Ед. изм.", validators=[Optional()])
    submit = SubmitField("Добавить показатель")


class DocumentUploadForm(FlaskForm):
    file = FileField("Файл")
    title = StringField("Название документа", validators=[Optional()])
    document_type = SelectField(
        "Тип документа",
        choices=DOCUMENT_TYPE_CHOICES,
        validators=[DataRequired()],
    )
    version = StringField("Версия", default="v1", validators=[Optional()])
    status = SelectField(
        "Статус",
        choices=DOCUMENT_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    submit = SubmitField("Загрузить")


class RemarkForm(FlaskForm):
    related_entity_type = HiddenField(validators=[DataRequired()])
    related_entity_id = HiddenField(validators=[DataRequired()])
    project_id = HiddenField(validators=[Optional()])
    initiative_id = HiddenField(validators=[Optional()])
    output_id = HiddenField(validators=[Optional()])
    related_output_type = HiddenField(validators=[Optional()])
    related_output_id = HiddenField(validators=[Optional()])
    document_id = HiddenField(validators=[Optional()])
    section_key = StringField("Раздел", validators=[Optional()])
    author_user_id = SelectField(
        "Автор",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    assignee_user_id = SelectField(
        "Ответственный",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    text = TextAreaField("Текст замечания", validators=[DataRequired()])
    status = SelectField(
        "Статус",
        choices=REMARK_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    due_date = DateField("Срок отработки", validators=[Optional()])
    resolution_comment = TextAreaField("Комментарий по отработке", validators=[Optional()])
    return_url = HiddenField(validators=[Optional()])
    submit = SubmitField("Добавить замечание")


class RemarkStatusForm(FlaskForm):
    status = SelectField(
        "Статус",
        choices=REMARK_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    assignee_user_id = SelectField(
        "Ответственный",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    due_date = DateField("Срок отработки", validators=[Optional()])
    resolution_comment = TextAreaField("Комментарий по отработке", validators=[Optional()])
    return_url = HiddenField(validators=[Optional()])
    submit = SubmitField("Обновить")


class TaskForm(FlaskForm):
    title = StringField("Заголовок", validators=[DataRequired()])
    description = TextAreaField("Описание", validators=[Optional()])
    type_ = SelectField(
        "Тип",
        choices=[
            ("task", "Задача"),
            ("story", "История"),
            ("bug", "Дефект"),
            ("epic", "Эпик"),
        ],
        validators=[DataRequired()],
    )
    status = SelectField(
        "Статус",
        choices=TASK_STATUS_CHOICES,
        validators=[DataRequired()],
    )
    priority = SelectField(
        "Приоритет",
        choices=PRIORITY_CHOICES,
        validators=[DataRequired()],
    )
    assignee_id = SelectField(
        "Исполнитель",
        coerce=_coerce_optional_int,
        validators=[Optional()],
    )
    story_points = IntegerField(
        "Story points (1 СП = 1 р.д. = 8 ч)",
        validators=[Optional(), NumberRange(min=0, max=9999)],
    )
    estimated_cost = DecimalField(
        "Оценка затрат",
        places=2,
        validators=[Optional(), NumberRange(min=Decimal("0"))],
    )
    start_date = DateField("Дата начала", validators=[Optional()])
    due_date = DateField("Срок завершения", validators=[Optional()])
    submit = SubmitField("Сохранить")


class TaskCommentForm(FlaskForm):
    body = TextAreaField("Комментарий", validators=[DataRequired()])
    submit = SubmitField("Добавить комментарий")


class UserForm(FlaskForm):
    full_name = StringField("ФИО", validators=[DataRequired()])
    email = StringField("Email", validators=[DataRequired(), Email()])
    role = SelectField("Роль", choices=ROLE_CHOICES, validators=[DataRequired()])
    employee_number = StringField("Табельный номер", validators=[Optional()])
    department = StringField("Подразделение", validators=[Optional()])
    position = StringField("Должность", validators=[Optional()])
    submit = SubmitField("Добавить")
