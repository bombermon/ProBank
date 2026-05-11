INITIATIVE_STATUS_CHOICES = [
    ("draft", "Черновик"),
    ("review", "На рассмотрении"),
    ("approved", "Утверждена"),
    ("rework", "На доработке"),
    ("rejected", "Отклонена"),
    ("project_created", "Проект открыт"),
    ("closed", "Закрыта"),
]

PROJECT_STATUS_CHOICES = [
    ("draft", "Черновик"),
    ("internal_review", "Внутреннее согласование"),
    ("office_review", "Согласование проектного офиса"),
    ("committee_review", "Коллегиальное рассмотрение"),
    ("active", "Активен"),
    ("on_hold", "Приостановлен"),
    ("closing", "Подготовка к закрытию"),
    ("closed", "Закрыт"),
]

TASK_STATUS_CHOICES = [
    ("todo", "К выполнению"),
    ("in_progress", "В работе"),
    ("review", "На проверке"),
    ("done", "Готово"),
]

PRIORITY_CHOICES = [
    ("low", "Низкий"),
    ("medium", "Средний"),
    ("high", "Высокий"),
    ("critical", "Критический"),
]

RISK_LEVEL_CHOICES = [
    ("low", "Низкий"),
    ("medium", "Средний"),
    ("high", "Высокий"),
]

INITIATIVE_PRIORITY_CHOICES = [
    ("low", "Низкий"),
    ("medium", "Средний"),
    ("high", "Высокий"),
]

ROLE_CHOICES = [
    ("project_manager", "Руководитель проекта"),
    ("it_manager", "ИТ-менеджер"),
    ("finance", "Финансовый департамент"),
    ("business", "Бизнес"),
    ("project_office", "Проектный офис"),
    ("administrator", "Администратор"),
    ("participant", "Участник проекта"),
]

APPROVAL_TYPE_CHOICES = [
    ("finance", "Финансовый департамент"),
    ("business", "Бизнес"),
    ("project_office", "Проектный офис"),
]

APPROVAL_STATUS_CHOICES = [
    ("pending", "Ожидает"),
    ("in_review", "В работе"),
    ("approved", "Согласовано"),
    ("rework", "На доработке"),
    ("rejected", "Отклонено"),
]

DECISION_TYPE_CHOICES = [
    ("initiative", "Инициатива"),
    ("project_open", "Открытие проекта"),
    ("change", "Изменение"),
    ("closure", "Закрытие"),
]

DECISION_STATUS_CHOICES = [
    ("pending", "Ожидает"),
    ("approved", "Одобрено"),
    ("rework", "Доработать"),
    ("rejected", "Отклонено"),
]

ASSIGNMENT_STATUS_CHOICES = [
    ("new", "Новое"),
    ("in_progress", "В работе"),
    ("completed", "Исполнено"),
    ("overdue", "Просрочено"),
    ("removed", "Снято с контроля"),
]

REMARK_STATUS_CHOICES = [
    ("new", "Новое"),
    ("in_progress", "В работе"),
    ("resolved", "Отработано"),
    ("rejected", "Отклонено"),
    ("overdue", "Просрочено"),
]

CHANGE_STATUS_CHOICES = [
    ("draft", "Черновик"),
    ("review", "На рассмотрении"),
    ("approved", "Утверждено"),
    ("implemented", "Внедрено"),
    ("rejected", "Отклонено"),
]

CLOSURE_STATUS_CHOICES = [
    ("draft", "Черновик"),
    ("review", "На согласовании"),
    ("approved", "Утверждено"),
    ("closed", "Закрыто"),
]

RISK_STATUS_CHOICES = [
    ("open", "Открыт"),
    ("monitoring", "На контроле"),
    ("mitigated", "Меры выполнены"),
    ("closed", "Закрыт"),
]

ATTACHMENT_ENTITY_CHOICES = {
    "initiative": "Инициатива",
    "project": "Проект",
    "change_request": "Изменение",
    "closure": "Закрытие",
    "committee_assignment": "Поручение КО",
}

DOCUMENT_TYPE_CHOICES = [
    ("opening", "Открытие проекта"),
    ("change", "Запрос на изменение"),
    ("closure", "Закрытие проекта"),
    ("board_protocol", "Протокол коллегиального органа"),
    ("board_decision", "Решение коллегиального органа"),
    ("assignment_extract", "Выписка по поручению"),
    ("budget_material", "Финансовые материалы"),
    ("resource_plan", "Ресурсный план"),
    ("effect_calculation", "Расчёт эффекта"),
    ("payoff_calculation", "Расчёт окупаемости"),
    ("other", "Прочий документ"),
]

DOCUMENT_STATUS_CHOICES = [
    ("draft", "Черновик"),
    ("review", "На рассмотрении"),
    ("approved", "Утверждено"),
    ("superseded", "Заменено новой версией"),
    ("archived", "Архив"),
]

OUTPUT_TYPE_LABELS = {
    "initiative": "Рассмотрение инициативы",
    "opening": "Открытие проекта",
    "change": "Запрос на изменение",
    "closure": "Закрытие проекта",
    "board_protocol": "Протокол коллегиального органа",
    "board_decision": "Решение коллегиального органа",
    "assignment_extract": "Выписка по поручению",
    "budget_material": "Финансовые материалы",
    "resource_plan": "Ресурсный план",
    "effect_calculation": "Расчёт эффекта",
    "payoff_calculation": "Расчёт окупаемости",
    "other": "Прочий выход",
    # Совместимость с ранее реализованными ссылками поручений.
    "project_open": "Открытие проекта",
    "change_request": "Запрос на изменение",
}

STATUS_LABELS = {
    **dict(INITIATIVE_STATUS_CHOICES),
    **dict(PROJECT_STATUS_CHOICES),
    **dict(TASK_STATUS_CHOICES),
    **dict(APPROVAL_STATUS_CHOICES),
    **dict(DECISION_STATUS_CHOICES),
    **dict(ASSIGNMENT_STATUS_CHOICES),
    **dict(REMARK_STATUS_CHOICES),
    **dict(CHANGE_STATUS_CHOICES),
    **dict(CLOSURE_STATUS_CHOICES),
    **dict(RISK_STATUS_CHOICES),
    **dict(DOCUMENT_STATUS_CHOICES),
}

ROLE_LABELS = dict(ROLE_CHOICES)
APPROVAL_TYPE_LABELS = dict(APPROVAL_TYPE_CHOICES)
DECISION_TYPE_LABELS = dict(DECISION_TYPE_CHOICES)
PRIORITY_LABELS = dict(PRIORITY_CHOICES)
RISK_LEVEL_LABELS = dict(RISK_LEVEL_CHOICES)
RISK_STATUS_LABELS = dict(RISK_STATUS_CHOICES)
REMARK_STATUS_LABELS = dict(REMARK_STATUS_CHOICES)
DOCUMENT_TYPE_LABELS = dict(DOCUMENT_TYPE_CHOICES)
DOCUMENT_STATUS_LABELS = dict(DOCUMENT_STATUS_CHOICES)
