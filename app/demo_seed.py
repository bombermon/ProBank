from __future__ import annotations

import shutil
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import click
from flask import current_app
from sqlalchemy import or_

from .extensions import db
from .models import (
    AuditLog,
    BudgetLine,
    ChangeRequest,
    CommitteeAssignment,
    CommitteeDecision,
    DocumentAttachment,
    DocumentRecord,
    EffectMetric,
    Initiative,
    ManagementOutput,
    Project,
    ProjectApproval,
    ProjectClosure,
    ProjectRisk,
    ProjectVersion,
    Remark,
    Task,
    TaskComment,
    User,
)
from .utils import (
    create_project_version,
    ensure_document_record_for_attachment,
    ensure_project_approvals,
    get_entity_output,
    get_or_create_management_output,
    infer_document_type,
    normalize_output_type,
)

LEGACY_USER_EMAILS = {
    "a.orlov@bank.local",
    "e.smirnova@bank.local",
    "m.kim@bank.local",
}
LEGACY_INITIATIVE_CODES = {"INIT-CORE"}
LEGACY_PROJECT_CODES = {"CORE"}


def register_cli(app):
    @app.cli.command("seed-demo")
    @click.option(
        "--reset",
        is_flag=True,
        help="Очистить все прикладные данные и загрузки перед заполнением демо-контуром.",
    )
    def seed_demo_command(reset):
        summary = seed_demo_data(reset=reset)
        click.echo(
            "Демо-данные ProBank обновлены: "
            + ", ".join(f"{key}={value}" for key, value in summary.items())
        )


def seed_demo_data(reset=False):
    today = date.today()
    dataset = _build_demo_dataset(today)
    summary = Counter()

    if reset:
        _reset_all_data()
    else:
        _purge_existing_demo_slice(dataset)

    users = _seed_users(dataset["users"], summary)
    initiatives = _seed_initiatives(dataset["initiatives"], users, summary)
    projects = _seed_projects(dataset["projects"], initiatives, users, summary)
    _seed_management_outputs_and_documents(initiatives, projects, summary)
    _seed_remarks(initiatives, projects, users, summary)

    db.session.commit()
    summary["users"] = len(dataset["users"])
    summary["initiatives"] = len(dataset["initiatives"])
    summary["projects"] = len(dataset["projects"])
    summary["management_outputs"] = ManagementOutput.query.count()
    summary["document_records"] = DocumentRecord.query.count()
    summary["remarks"] = Remark.query.count()
    summary["open_initiatives_without_project"] = sum(
        1 for item in initiatives.values() if not item.projects
    )
    summary["projects_with_changes"] = sum(
        1 for item in projects.values() if item.change_requests
    )
    summary["projects_with_closure"] = sum(1 for item in projects.values() if item.closure)

    return dict(summary)


def _build_demo_dataset(today):
    def days(offset):
        return today + timedelta(days=offset)

    users = [
        {
            "full_name": "Андрей Воронцов",
            "email": "a.vorontsov@probank.local",
            "role": "project_manager",
        },
        {
            "full_name": "Ирина Белова",
            "email": "i.belova@probank.local",
            "role": "project_manager",
        },
        {
            "full_name": "Дмитрий Гусев",
            "email": "d.gusev@probank.local",
            "role": "project_manager",
        },
        {
            "full_name": "Ольга Крылова",
            "email": "o.krylova@probank.local",
            "role": "it_manager",
        },
        {
            "full_name": "Павел Нестеров",
            "email": "p.nesterov@probank.local",
            "role": "it_manager",
        },
        {
            "full_name": "Кирилл Руднев",
            "email": "k.rudnev@probank.local",
            "role": "it_manager",
        },
        {
            "full_name": "Светлана Морозова",
            "email": "s.morozova@probank.local",
            "role": "finance",
        },
        {
            "full_name": "Екатерина Дроздова",
            "email": "e.drozdova@probank.local",
            "role": "finance",
        },
        {
            "full_name": "Марина Белкина",
            "email": "m.belkina@probank.local",
            "role": "business",
        },
        {
            "full_name": "Артем Киселев",
            "email": "a.kiselev@probank.local",
            "role": "business",
        },
        {
            "full_name": "Юлия Тарасова",
            "email": "j.tarasova@probank.local",
            "role": "project_office",
        },
        {
            "full_name": "Роман Ефимов",
            "email": "r.efimov@probank.local",
            "role": "project_office",
        },
        {
            "full_name": "Наталья Зайцева",
            "email": "n.zaitseva@probank.local",
            "role": "participant",
        },
        {
            "full_name": "Денис Лавров",
            "email": "d.lavrov@probank.local",
            "role": "participant",
        },
        {
            "full_name": "Виктория Соколова",
            "email": "v.sokolova@probank.local",
            "role": "participant",
        },
    ]

    initiatives = [
        {
            "code": "INIT-MOB-26",
            "name": "Развитие мобильного приложения ProBank Online",
            "description": (
                "Инициатива направлена на развитие клиентского мобильного канала: "
                "цифровая регистрация, уведомления по операциям высокого риска, "
                "обратная связь клиента и выпуск релизов по единому контуру согласования."
            ),
            "sponsor_name": "Сергей Кулагин, блок розничного бизнеса",
            "business_owner": "Дирекция дистанционного обслуживания",
            "expected_budget": money("18500000"),
            "currency": "RUB",
            "expected_effect": (
                "Рост доли активных пользователей мобильного приложения, сокращение времени "
                "обработки обращений и повышение NPS по цифровому каналу."
            ),
            "target_start_date": days(-170),
            "target_end_date": days(210),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Инвестиционный комитет",
                "protocol_number": "ИК-04/2026",
                "meeting_date": days(-150),
                "status": "approved",
                "summary": (
                    "Одобрить инициативу и поручить блоку розничного бизнеса представить "
                    "уточненную дорожную карту мобильных релизов и метрики цифрового сервиса."
                ),
                "actor": "Юлия Тарасова",
            },
        },
        {
            "code": "INIT-KRD-26",
            "name": "Модернизация кредитного конвейера для МСБ",
            "description": (
                "Инициатива по ускорению маршрута кредитной заявки МСБ, обновлению скорингового "
                "контура и сокращению ручных проверок на этапе кредитного решения."
            ),
            "sponsor_name": "Игорь Степанов, корпоративный бизнес",
            "business_owner": "Департамент кредитных продуктов МСБ",
            "expected_budget": money("24600000"),
            "currency": "RUB",
            "expected_effect": (
                "Сокращение среднего SLA кредитного решения, рост конверсии одобрений и "
                "уменьшение доли ручных корректировок заявки."
            ),
            "target_start_date": days(-145),
            "target_end_date": days(240),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Кредитный комитет по развитию процессов",
                "protocol_number": "КК-02/2026",
                "meeting_date": days(-132),
                "status": "approved",
                "summary": (
                    "Поддержать инициативу и поручить кредитному блоку согласовать "
                    "целевые SLA, а также модель интеграции со скоринговым контуром."
                ),
                "actor": "Роман Ефимов",
            },
        },
        {
            "code": "INIT-POF-26",
            "name": "Автоматизация внутреннего согласования проектных выходов",
            "description": (
                "Инициатива по созданию единого контура подготовки и согласования выходов "
                "на коллегиальные органы, включая решения, поручения и контроль исполнения."
            ),
            "sponsor_name": "Анна Демина, проектный офис",
            "business_owner": "Проектный офис банка",
            "expected_budget": money("8400000"),
            "currency": "RUB",
            "expected_effect": (
                "Сокращение срока подготовки пакета материалов и прозрачность статусов "
                "согласования по всему портфелю проектов."
            ),
            "target_start_date": days(-110),
            "target_end_date": days(170),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Комитет по внутренней эффективности",
                "protocol_number": "КЭ-03/2026",
                "meeting_date": days(-102),
                "status": "approved",
                "summary": (
                    "Одобрить инициативу и поручить проектному офису запустить пилот "
                    "на портфеле ИТ-инициатив с еженедельной отчетностью по статусам."
                ),
                "actor": "Юлия Тарасова",
            },
        },
        {
            "code": "INIT-ANL-26",
            "name": "Витрина управленческой аналитики проектного портфеля",
            "description": (
                "Инициатива по созданию витрины данных и дашбордов для руководителей "
                "по инициативам, проектам, рискам, задачам и согласованиям."
            ),
            "sponsor_name": "Наталья Орехова, блок стратегии",
            "business_owner": "Управление архитектуры данных",
            "expected_budget": money("14200000"),
            "currency": "RUB",
            "expected_effect": (
                "Единое управленческое представление по проектному портфелю и "
                "сокращение времени подготовки сводной отчетности."
            ),
            "target_start_date": days(-240),
            "target_end_date": days(-20),
            "status": "closed",
            "priority": "medium",
            "decision": {
                "committee_name": "Инвестиционный комитет",
                "protocol_number": "ИК-11/2025",
                "meeting_date": days(-220),
                "status": "approved",
                "summary": (
                    "Одобрить инициативу и поручить управлению данных обеспечить "
                    "поэтапный ввод дашбордов для проектного комитета и проектного офиса."
                ),
                "actor": "Роман Ефимов",
            },
        },
        {
            "code": "INIT-CRM-26",
            "name": "Развитие CRM и фронтальной платформы обслуживания",
            "description": (
                "Инициатива по развитию CRM 360 и фронтальной платформы обслуживания "
                "с омниканальной моделью клиентских событий."
            ),
            "sponsor_name": "Вадим Головин, блок клиентских сервисов",
            "business_owner": "Дирекция фронтальных решений",
            "expected_budget": money("26400000"),
            "currency": "RUB",
            "expected_effect": (
                "Рост продаж через фронтальные каналы, повышение полноты клиентской "
                "карточки и снижение времени обработки обращения."
            ),
            "target_start_date": days(-130),
            "target_end_date": days(260),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Клиентский комитет",
                "protocol_number": "ККС-01/2026",
                "meeting_date": days(-118),
                "status": "approved",
                "summary": (
                    "Поддержать инициативу и поручить блоку клиентских сервисов "
                    "зафиксировать приоритеты первого релиза CRM 360."
                ),
                "actor": "Юлия Тарасова",
            },
        },
        {
            "code": "INIT-RSK-26",
            "name": "Автоматизация обработки операционных и проектных рисков",
            "description": (
                "Инициатива по унификации учета рисков, автоматизации контрольных "
                "мероприятий и выстраиванию маршрута эскалации на коллегиальные органы."
            ),
            "sponsor_name": "Тимур Яшин, департамент рисков",
            "business_owner": "Департамент управления рисками",
            "expected_budget": money("10900000"),
            "currency": "RUB",
            "expected_effect": (
                "Сокращение времени на консолидацию рисков и повышение качества контроля "
                "мер реагирования по проектному портфелю."
            ),
            "target_start_date": days(-95),
            "target_end_date": days(190),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Риск-комитет",
                "protocol_number": "РК-06/2026",
                "meeting_date": days(-82),
                "status": "approved",
                "summary": (
                    "Поддержать инициативу и поручить департаменту рисков уточнить "
                    "модель критичности и целевые контрольные сроки по эскалации."
                ),
                "actor": "Роман Ефимов",
            },
        },
        {
            "code": "INIT-DOC-26",
            "name": "Развитие корпоративного документооборота",
            "description": (
                "Инициатива по переводу проектных и служебных документов в единый "
                "цифровой маршрут согласования с архивом решений и приложений."
            ),
            "sponsor_name": "Лариса Жданова, административный блок",
            "business_owner": "Управление корпоративного документооборота",
            "expected_budget": money("12600000"),
            "currency": "RUB",
            "expected_effect": (
                "Снижение доли бумажных согласований, сокращение времени маршрута и "
                "повышение прозрачности исполнения решений."
            ),
            "target_start_date": days(-260),
            "target_end_date": days(-10),
            "status": "closed",
            "priority": "medium",
            "decision": {
                "committee_name": "Комитет по внутренней эффективности",
                "protocol_number": "КЭ-09/2025",
                "meeting_date": days(-248),
                "status": "approved",
                "summary": (
                    "Одобрить инициативу и поручить административному блоку обеспечить "
                    "поэтапный отказ от бумажных приложений по проектным материалам."
                ),
                "actor": "Юлия Тарасова",
            },
        },
        {
            "code": "INIT-BGT-26",
            "name": "API-интеграция с системой бюджетирования",
            "description": (
                "Инициатива по интеграции проектного контура с системой бюджетирования "
                "для передачи лимитов, статей бюджета и факта согласований."
            ),
            "sponsor_name": "Оксана Рябова, финансовый департамент",
            "business_owner": "Финансовый департамент",
            "expected_budget": money("9400000"),
            "currency": "RUB",
            "expected_effect": (
                "Снижение числа ручных сверок по бюджету проектов и ускорение подготовки "
                "финансовых материалов для комитетов."
            ),
            "target_start_date": days(-80),
            "target_end_date": days(220),
            "status": "project_created",
            "priority": "high",
            "decision": {
                "committee_name": "Финансовый комитет",
                "protocol_number": "ФК-03/2026",
                "meeting_date": days(-74),
                "status": "approved",
                "summary": (
                    "Поддержать инициативу и поручить финансовому департаменту "
                    "согласовать состав бюджетных атрибутов первого релиза API."
                ),
                "actor": "Светлана Морозова",
            },
        },
        {
            "code": "INIT-STACK-26",
            "name": "Миграция внутренних сервисов на импортонезависимый стек",
            "description": (
                "Инициатива по переводу внутренних сервисов проектного контура и связанных "
                "интеграций на импортонезависимые технологические компоненты."
            ),
            "sponsor_name": "Георгий Савельев, ИТ-блок",
            "business_owner": "Управление платформенной архитектуры",
            "expected_budget": money("16400000"),
            "currency": "RUB",
            "expected_effect": (
                "Снижение инфраструктурных рисков, повышение технологической устойчивости "
                "и снижение зависимости от внешних поставщиков."
            ),
            "target_start_date": days(-25),
            "target_end_date": days(320),
            "status": "approved",
            "priority": "medium",
            "decision": {
                "committee_name": "Архитектурный комитет",
                "protocol_number": "АК-07/2026",
                "meeting_date": days(-14),
                "status": "approved",
                "summary": (
                    "Одобрить инициативу и поручить ИТ-блоку подготовить поэтапный план "
                    "миграции и перечень критичных интеграционных зависимостей."
                ),
                "actor": "Павел Нестеров",
            },
        },
        {
            "code": "INIT-PMO-26",
            "name": "Развитие внутреннего проектного офиса",
            "description": (
                "Инициатива по стандартизации процессов проектного офиса, единой модели "
                "ролей, SLA по согласованиям и расширенной отчетности по поручениям."
            ),
            "sponsor_name": "Анна Демина, проектный офис",
            "business_owner": "Проектный офис банка",
            "expected_budget": money("6900000"),
            "currency": "RUB",
            "expected_effect": (
                "Повышение прозрачности проектного управления, сокращение ручных операций "
                "и единый стандарт работы с комитетными материалами."
            ),
            "target_start_date": days(10),
            "target_end_date": days(260),
            "status": "review",
            "priority": "medium",
            "decision": {
                "committee_name": "Комитет по внутренней эффективности",
                "protocol_number": "КЭ-05/2026",
                "meeting_date": days(-6),
                "status": "rework",
                "summary": (
                    "Вернуть инициативу на доработку и поручить проектному офису "
                    "уточнить модель ролей, метрики SLA и целевой контур поддержки пользователей."
                ),
                "actor": "Роман Ефимов",
            },
        },
    ]

    projects = [
        {
            "code": "MOBAPP",
            "initiative_code": "INIT-MOB-26",
            "name": "Развитие мобильного приложения ProBank Online 2026",
            "description": (
                "Программа развития мобильного канала с фокусом на цифровую регистрацию, "
                "уведомления по операциям высокого риска и повышение стабильности клиентского пути."
            ),
            "expected_effect": (
                "Увеличение числа активных цифровых клиентов, снижение количества "
                "повторных обращений и повышение конверсии в дистанционные продажи."
            ),
            "risk_summary": (
                "Сжатые сроки релизов, зависимость от антифрод-контуров и высокая "
                "чувствительность клиентского канала к качеству поставки."
            ),
            "scope_summary": (
                "Мобильное приложение, интеграции с CRM, push-канал, аналитика "
                "клиентских событий и проектный контур релизного согласования."
            ),
            "budget_amount": money("17800000"),
            "currency": "RUB",
            "cost_center": "CC-DB-01",
            "department": "Дирекция дистанционных каналов",
            "start_date": days(-130),
            "end_date": days(185),
            "status": "active",
            "risk_level": "medium",
            "team": {
                "pm": "a.vorontsov@probank.local",
                "it": "o.krylova@probank.local",
                "business": "m.belkina@probank.local",
                "finance": "s.morozova@probank.local",
                "office": "j.tarasova@probank.local",
                "delivery": "n.zaitseva@probank.local",
            },
            "workstreams": [
                "цифровой регистрации клиента",
                "push-уведомлениям по операциям высокого риска",
                "витрине обращений клиента в мобильном канале",
                "пакету материалов на еженедельный steering",
                "контрольным метрикам DAU и конверсии",
                "пилотному релизу для ограниченной аудитории",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-02/2026",
                "meeting_date": days(-118),
                "status": "approved",
                "summary": (
                    "Открыть проект и поручить команде цифровых каналов ежемесячно "
                    "выносить на комитет статус по релизам и эффектам."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Светлана Морозова",
                    "comment": "Лимит CAPEX подтвержден, резерв по интеграциям принят.",
                    "reviewed_at": days(-121),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Марина Белкина",
                    "comment": "Бизнес-требования подтверждены, релиз разбит на две волны.",
                    "reviewed_at": days(-120),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Юлия Тарасова",
                    "comment": "Паспорт проекта принят, состав выходов согласован.",
                    "reviewed_at": days(-117),
                },
            },
            "risks": [
                {
                    "title": "Зависимость релиза от антифрод-сервиса",
                    "description": (
                        "Изменения в мобильном канале зависят от готовности антифрод-API "
                        "и синхронизации справочников событий."
                    ),
                    "probability": "medium",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": (
                        "Фиксировать контрольные точки интеграции еженедельно и "
                        "держать резервный сценарий деградации сервиса."
                    ),
                    "owner_name": "Ольга Крылова",
                },
                {
                    "title": "Риск снижения клиентского NPS на этапе пилота",
                    "description": (
                        "При частичных релизах возможно увеличение числа обращений в поддержку "
                        "и негативная оценка цифровой регистрации."
                    ),
                    "probability": "low",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Запускать пилот на ограниченном сегменте и подготовить FAQ для поддержки.",
                    "owner_name": "Марина Белкина",
                },
            ],
            "effect_metrics": [
                ("Доля активных пользователей мобильного канала", "48", "57", "53", "%"),
                ("Среднее время ответа на цифровое обращение", "18", "9", "11", "ч"),
            ],
            "changes": [],
            "closure": None,
        },
        {
            "code": "KREDPIPE",
            "initiative_code": "INIT-KRD-26",
            "name": "Кредитный конвейер МСБ 2.0",
            "description": (
                "Проект модернизации кредитного конвейера МСБ с обновлением скорингового "
                "контура, маршрутов согласования и интеграций с внешними сервисами."
            ),
            "expected_effect": (
                "Сокращение времени кредитного решения и снижение доли ручной "
                "верификации заявок при сохранении качества портфеля."
            ),
            "risk_summary": (
                "Высокая зависимость от внешних сервисов БКИ, необходимость "
                "выдержать SLA интеграций и согласовать правила андеррайтинга."
            ),
            "scope_summary": (
                "Кредитный конвейер, скоринг, внешние бюро, контроль SLA, "
                "решения кредитного комитета и мониторинг исполнения."
            ),
            "budget_amount": money("23850000"),
            "currency": "RUB",
            "cost_center": "CC-CRD-04",
            "department": "Департамент кредитных продуктов МСБ",
            "start_date": days(-120),
            "end_date": days(220),
            "status": "active",
            "risk_level": "high",
            "team": {
                "pm": "i.belova@probank.local",
                "it": "p.nesterov@probank.local",
                "business": "a.kiselev@probank.local",
                "finance": "e.drozdova@probank.local",
                "office": "r.efimov@probank.local",
                "delivery": "d.lavrov@probank.local",
            },
            "workstreams": [
                "маршруту кредитной заявки МСБ",
                "архитектуре скорингового контура",
                "обмену с бюро кредитных историй",
                "материалам для кредитного комитета",
                "мониторингу SLA внешних сервисов",
                "плану промышленного запуска",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-05/2026",
                "meeting_date": days(-111),
                "status": "approved",
                "summary": (
                    "Открыть проект и поручить кредитному блоку ежемесячно "
                    "подтверждать готовность внешних интеграций и качество скоринга."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Екатерина Дроздова",
                    "comment": "Финансовая модель принята с резервом на внешние сервисы.",
                    "reviewed_at": days(-114),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Артем Киселев",
                    "comment": "Маршрут заявки и целевые SLA согласованы.",
                    "reviewed_at": days(-113),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Роман Ефимов",
                    "comment": "Проект открыт, базовый набор выходов сформирован.",
                    "reviewed_at": days(-110),
                },
            },
            "risks": [
                {
                    "title": "Нестабильность SLA внешних бюро кредитных историй",
                    "description": (
                        "Нарушение SLA внешних сервисов может приводить к задержкам "
                        "вынесения заявки на решение."
                    ),
                    "probability": "high",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": "Заключить SLA-приложение и подготовить fallback-маршрут проверки.",
                    "owner_name": "Павел Нестеров",
                },
                {
                    "title": "Рост доли ручной верификации заемщика",
                    "description": (
                        "Возможна просадка эффекта, если правила андеррайтинга не будут "
                        "согласованы с бизнесом в полном объеме."
                    ),
                    "probability": "medium",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Проводить еженедельный разбор исключений и согласовывать пороги скоринга.",
                    "owner_name": "Артем Киселев",
                },
            ],
            "effect_metrics": [
                ("Среднее SLA кредитного решения", "4.6", "2.8", "3.4", "дня"),
                ("Доля ручной обработки заявок", "38", "18", "24", "%"),
            ],
            "changes": [
                {
                    "code": "CHG-KREDPIPE-1",
                    "title": "Расширение интеграции со скоринговым сервисом региональных гарантийных фондов",
                    "description": (
                        "Изменение необходимо для охвата дополнительных сценариев "
                        "скоринга и уменьшения ручных согласований по региональным кейсам."
                    ),
                    "status": "implemented",
                    "budget_delta": money("950000"),
                    "end_shift_days": 14,
                    "effect_note": "Добавлен эффект по ускорению рассмотрения региональных заявок.",
                    "risk_note": "Появилась дополнительная зависимость от шлюза межсистемного обмена.",
                    "scope_note": "Расширен состав интеграций с региональными гарантийными фондами.",
                    "decision": {
                        "committee_name": "Кредитный комитет по изменениям",
                        "protocol_number": "КК-06/2026",
                        "meeting_date": days(-38),
                        "status": "approved",
                        "summary": (
                            "Одобрить изменение и поручить команде проекта актуализировать "
                            "план внедрения и контроль внешнего SLA по новым интеграциям."
                        ),
                    },
                },
                {
                    "code": "CHG-KREDPIPE-2",
                    "title": "Корректировка этапа верификации заемщика и SLA внешних сервисов",
                    "description": (
                        "На этапе опытной эксплуатации выявлена необходимость "
                        "скорректировать последовательность верификации и целевые SLA сервисов."
                    ),
                    "status": "review",
                    "budget_delta": money("420000"),
                    "end_shift_days": 21,
                    "effect_note": "Добавлен эффект по снижению числа повторных запросов документов.",
                    "risk_note": "Повышается нагрузка на операционный контроль и команду интеграции.",
                    "scope_note": "Изменен контур проверки клиента и контрольных уведомлений.",
                    "decision": {
                        "committee_name": "Кредитный комитет по изменениям",
                        "protocol_number": "КК-09/2026",
                        "meeting_date": days(-7),
                        "status": "rework",
                        "summary": (
                            "Вернуть изменение на доработку и поручить команде уточнить "
                            "экономический эффект и контрольную схему SLA внешних сервисов."
                        ),
                    },
                },
            ],
            "closure": None,
        },
        {
            "code": "PBFLOW",
            "initiative_code": "INIT-POF-26",
            "name": "Контур согласования проектных выходов ProBank",
            "description": (
                "Проект создания единого рабочего контура для инициатив, проектов, "
                "изменений и решений коллегиальных органов внутри ProBank."
            ),
            "expected_effect": (
                "Сокращение ручных операций проектного офиса, единый архив решений "
                "и повышение прозрачности поручений."
            ),
            "risk_summary": (
                "Зависимость от согласования целевой роли проектного офиса и "
                "необходимость синхронизации требований нескольких подразделений."
            ),
            "scope_summary": (
                "Shell-интерфейс, карточки сущностей, выходы на комитеты, "
                "поручения, история изменений и аналитика."
            ),
            "budget_amount": money("8350000"),
            "currency": "RUB",
            "cost_center": "CC-PMO-02",
            "department": "Проектный офис банка",
            "start_date": days(-90),
            "end_date": days(150),
            "status": "internal_review",
            "risk_level": "medium",
            "team": {
                "pm": "d.gusev@probank.local",
                "it": "k.rudnev@probank.local",
                "business": "m.belkina@probank.local",
                "finance": "s.morozova@probank.local",
                "office": "j.tarasova@probank.local",
                "delivery": "v.sokolova@probank.local",
            },
            "workstreams": [
                "реестру выходов на коллегиальные органы",
                "маршруту внутреннего согласования",
                "шаблонам решений и поручений",
                "интеграции с карточками инициатив и проектов",
                "дашборду статусов согласования",
                "пилоту на портфеле ИТ-инициатив",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-10/2026",
                "meeting_date": days(-12),
                "status": "rework",
                "summary": (
                    "Вернуть материалы на доработку и поручить проектному офису "
                    "уточнить модель ролей, SLA согласования и сценарии поддержки пользователей."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "rework",
                    "reviewer": "Светлана Морозова",
                    "comment": "Нужно детализировать CAPEX/OPEX и этапность поставки.",
                    "reviewed_at": days(-17),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Марина Белкина",
                    "comment": "Бизнес-ценность подтверждена, требуется доработка паспорта.",
                    "reviewed_at": days(-16),
                },
                "project_office": {
                    "status": "pending",
                    "reviewer": "Юлия Тарасова",
                    "comment": "Ожидается доработка паспорта и маршрутной схемы.",
                    "reviewed_at": None,
                },
            },
            "risks": [
                {
                    "title": "Несогласованность требований подразделений к маршруту согласования",
                    "description": (
                        "Разные блоки по-разному трактуют состав проектных выходов "
                        "и модель исполнения поручений."
                    ),
                    "probability": "medium",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": "Проводить рабочие сессии с блоками и фиксировать единый glossary.",
                    "owner_name": "Юлия Тарасова",
                },
                {
                    "title": "Перегрузка проектного офиса на этапе внедрения",
                    "description": "На пилоте возрастает объем ручной поддержки и методологической доработки.",
                    "probability": "medium",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Сформировать выделенный пилотный контур и график сопровождения пользователей.",
                    "owner_name": "Дмитрий Гусев",
                },
            ],
            "effect_metrics": [
                ("Срок подготовки пакета на комитет", "12", "6", "", "раб. дней"),
                ("Доля выходов с полной историей решений", "5", "100", "", "%"),
            ],
            "changes": [],
            "closure": None,
        },
        {
            "code": "ANVDWH",
            "initiative_code": "INIT-ANL-26",
            "name": "Витрина аналитики проектного портфеля",
            "description": (
                "Проект создания витрины данных и управленческих дашбордов по инициативам, "
                "проектам, рискам, задачам и согласованиям."
            ),
            "expected_effect": (
                "Сокращение времени подготовки аналитики и повышение прозрачности портфеля "
                "для проектного комитета и проектного офиса."
            ),
            "risk_summary": (
                "Качество исходных данных и согласованность справочников между источниками."
            ),
            "scope_summary": (
                "Витрина данных, ETL-контур, управленческие дашборды, выгрузки "
                "по портфелю и контроль качества данных."
            ),
            "budget_amount": money("14200000"),
            "currency": "RUB",
            "cost_center": "CC-DATA-03",
            "department": "Управление архитектуры данных",
            "start_date": days(-250),
            "end_date": days(-18),
            "status": "closed",
            "risk_level": "low",
            "team": {
                "pm": "d.gusev@probank.local",
                "it": "k.rudnev@probank.local",
                "business": "a.kiselev@probank.local",
                "finance": "e.drozdova@probank.local",
                "office": "r.efimov@probank.local",
                "delivery": "v.sokolova@probank.local",
            },
            "workstreams": [
                "модели данных проектного портфеля",
                "контуру витрин и ETL",
                "расчету KPI по срокам и бюджету",
                "пакету управленческой отчетности",
                "контролю качества источников",
                "переводу дашборда в промышленную эксплуатацию",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-14/2025",
                "meeting_date": days(-235),
                "status": "approved",
                "summary": (
                    "Открыть проект и поручить управлению данных обеспечить "
                    "поэтапную поставку дашбордов для проектного комитета."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Екатерина Дроздова",
                    "comment": "Затраты подтверждены, резерв использован в пределах лимита.",
                    "reviewed_at": days(-232),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Артем Киселев",
                    "comment": "Потребность в дашборде подтверждена всеми блоками.",
                    "reviewed_at": days(-231),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Роман Ефимов",
                    "comment": "Проект успешно завершен и передан в промышленную эксплуатацию.",
                    "reviewed_at": days(-24),
                },
            },
            "risks": [
                {
                    "title": "Несогласованность источников данных по статусам проектов",
                    "description": "Источники по задачам, проектам и рискам обновляются с разной периодичностью.",
                    "probability": "low",
                    "impact": "medium",
                    "status": "mitigated",
                    "mitigation_plan": "Согласован единый регламент загрузки и контроль сверки справочников.",
                    "owner_name": "Кирилл Руднев",
                },
                {
                    "title": "Риск снижения доверия к аналитике при расхождении ручных отчетов",
                    "description": "Руководители могут продолжить использовать локальные Excel-отчеты.",
                    "probability": "low",
                    "impact": "low",
                    "status": "closed",
                    "mitigation_plan": "Согласован единый эталон витрины и регламент публикации.",
                    "owner_name": "Роман Ефимов",
                },
            ],
            "effect_metrics": [
                ("Время подготовки еженедельного свода по портфелю", "6", "1", "1", "ч"),
                ("Доля показателей, собираемых автоматически", "28", "92", "91", "%"),
            ],
            "changes": [],
            "closure": {
                "status": "closed",
                "actual_end_date": days(-16),
                "actual_budget_amount": money("13940000"),
                "actual_effect": (
                    "Еженедельная управленческая аналитика формируется автоматически, "
                    "свод по портфелю переведен в единый дашборд."
                ),
                "result_summary": (
                    "Проект завершен, дашборд принят в эксплуатацию проектным офисом и блоком стратегии."
                ),
                "lessons_learned": (
                    "На раннем этапе необходимо фиксировать единый перечень источников и владельцев данных."
                ),
                "decision": {
                    "committee_name": "Проектный комитет",
                    "protocol_number": "ПК-04/2026",
                    "meeting_date": days(-9),
                    "status": "approved",
                    "summary": (
                        "Утвердить закрытие проекта и поручить проектному офису "
                        "включить дашборд в постоянный управленческий цикл."
                    ),
                },
            },
        },
        {
            "code": "CRM360",
            "initiative_code": "INIT-CRM-26",
            "name": "CRM 360 и фронтальная платформа обслуживания",
            "description": (
                "Проект развития CRM 360, единой карточки клиента и событийной модели "
                "фронтальной платформы обслуживания."
            ),
            "expected_effect": (
                "Рост продаж в фронтальных каналах, снижение времени обработки обращения "
                "и повышение полноты клиентской информации."
            ),
            "risk_summary": (
                "Высокая интеграционная сложность, зависимость от контакт-центра и "
                "необходимость синхронизации нескольких бизнес-линий."
            ),
            "scope_summary": (
                "CRM 360, фронтальная платформа, контакт-центр, единая карточка клиента, "
                "архитектурный контур и аналитика клиентских событий."
            ),
            "budget_amount": money("26400000"),
            "currency": "RUB",
            "cost_center": "CC-CRM-07",
            "department": "Дирекция фронтальных решений",
            "start_date": days(-118),
            "end_date": days(250),
            "status": "active",
            "risk_level": "high",
            "team": {
                "pm": "a.vorontsov@probank.local",
                "it": "o.krylova@probank.local",
                "business": "m.belkina@probank.local",
                "finance": "e.drozdova@probank.local",
                "office": "j.tarasova@probank.local",
                "delivery": "d.lavrov@probank.local",
            },
            "workstreams": [
                "единой карточке клиента",
                "событийной модели фронтальной платформы",
                "интеграции с контакт-центром",
                "подготовке решения на архитектурный комитет",
                "метрикам омниканального сервиса",
                "пилоту на сегменте премиальных клиентов",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-06/2026",
                "meeting_date": days(-104),
                "status": "approved",
                "summary": (
                    "Открыть проект и поручить блоку клиентских сервисов представить "
                    "поэтапный план релизов CRM 360 и фронтальной платформы."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Екатерина Дроздова",
                    "comment": "Лимит подтвержден, нужен контроль внешних интеграций.",
                    "reviewed_at": days(-108),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Марина Белкина",
                    "comment": "Приоритет первого релиза согласован с каналами продаж.",
                    "reviewed_at": days(-107),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Юлия Тарасова",
                    "comment": "Проект принят в портфель, контрольные точки зафиксированы.",
                    "reviewed_at": days(-103),
                },
            },
            "risks": [
                {
                    "title": "Сложность синхронизации CRM и контакт-центра",
                    "description": (
                        "Изменения в клиентской карточке затрагивают несколько каналов "
                        "обслуживания и исторические интеграции."
                    ),
                    "probability": "high",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": "Вести выделенный контур интеграционных испытаний и еженедельный дизайн-ревью.",
                    "owner_name": "Ольга Крылова",
                },
                {
                    "title": "Риск несвоевременной подготовки материалов на архитектурный комитет",
                    "description": "Без архитектурного решения возможен перенос срока запуска пилота.",
                    "probability": "medium",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Назначить архитектурного куратора и вести пакет материалов по чек-листу.",
                    "owner_name": "Андрей Воронцов",
                },
            ],
            "effect_metrics": [
                ("Среднее время обработки клиентского обращения", "26", "14", "18", "мин"),
                ("Доля продаж с полной клиентской карточкой", "52", "83", "71", "%"),
            ],
            "changes": [
                {
                    "code": "CHG-CRM360-1",
                    "title": "Расширение контура клиентских событий и омниканальной аналитики",
                    "description": (
                        "Изменение необходимо для добавления событий из контакт-центра "
                        "и цифровых каналов в единую витрину CRM."
                    ),
                    "status": "approved",
                    "budget_delta": money("1350000"),
                    "end_shift_days": 28,
                    "effect_note": "Добавлен эффект по повышению полноты омниканальной аналитики.",
                    "risk_note": "Возрастает зависимость от SLA контакт-центра и интеграционной шины.",
                    "scope_note": "Расширен контур событий и витрина клиентских атрибутов.",
                    "decision": {
                        "committee_name": "Клиентский комитет",
                        "protocol_number": "ККС-04/2026",
                        "meeting_date": days(-5),
                        "status": "approved",
                        "summary": (
                            "Одобрить изменение и поручить команде CRM актуализировать "
                            "календарный план, пакет архитектурных ограничений и целевой эффект."
                        ),
                    },
                },
            ],
            "closure": None,
        },
        {
            "code": "RISKFLOW",
            "initiative_code": "INIT-RSK-26",
            "name": "Автоматизация обработки операционных и проектных рисков",
            "description": (
                "Проект по унификации реестра рисков, маршрутов согласования мер реагирования "
                "и эскалации критичных кейсов на коллегиальные органы."
            ),
            "expected_effect": (
                "Сокращение цикла согласования мер реагирования и повышение качества "
                "контроля за исполнением поручений по рискам."
            ),
            "risk_summary": (
                "Проект чувствителен к согласованию целевой модели критичности и "
                "готовности подразделений использовать единый реестр."
            ),
            "scope_summary": (
                "Реестр рисков, модель критичности, маршруты эскалации, поручения, "
                "аналитика по контрольным мероприятиям."
            ),
            "budget_amount": money("10900000"),
            "currency": "RUB",
            "cost_center": "CC-RSK-05",
            "department": "Департамент управления рисками",
            "start_date": days(-84),
            "end_date": days(175),
            "status": "committee_review",
            "risk_level": "high",
            "team": {
                "pm": "i.belova@probank.local",
                "it": "p.nesterov@probank.local",
                "business": "a.kiselev@probank.local",
                "finance": "s.morozova@probank.local",
                "office": "r.efimov@probank.local",
                "delivery": "n.zaitseva@probank.local",
            },
            "workstreams": [
                "реестру операционных и проектных рисков",
                "согласованию уровней критичности",
                "интеграции с системами мониторинга",
                "регламенту эскалации на комитет",
                "дашборду контрольных мероприятий",
                "пилоту на рисках ИТ-проектов",
            ],
            "opening_decision": {
                "committee_name": "Риск-комитет",
                "protocol_number": "РК-08/2026",
                "meeting_date": days(6),
                "status": "pending",
                "summary": (
                    "Материалы включены в повестку риск-комитета; поручить команде "
                    "уточнить критерии критичности и матрицу реагирования."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Светлана Морозова",
                    "comment": "Лимит подтвержден, требуется контроль этапности внедрения.",
                    "reviewed_at": days(-25),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Артем Киселев",
                    "comment": "Подразделение рисков согласовало целевой процесс.",
                    "reviewed_at": days(-24),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Роман Ефимов",
                    "comment": "Пакет материалов готов к коллегиальному рассмотрению.",
                    "reviewed_at": days(-21),
                },
            },
            "risks": [
                {
                    "title": "Несогласованность критериев критичности между подразделениями",
                    "description": (
                        "Разные функции банка используют собственные шкалы критичности "
                        "и сроки реакции по инцидентам."
                    ),
                    "probability": "high",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": "Закрепить единый классификатор и вынести спорные кейсы на риск-комитет.",
                    "owner_name": "Артем Киселев",
                },
                {
                    "title": "Риск неполного охвата событий из систем мониторинга",
                    "description": "Без полной интеграции часть кейсов останется в ручной обработке.",
                    "probability": "medium",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Согласовать wave-подключение систем мониторинга и план ручных обходов.",
                    "owner_name": "Павел Нестеров",
                },
            ],
            "effect_metrics": [
                ("Средний срок согласования мер реагирования", "9", "4", "", "раб. дней"),
                ("Доля рисков с автоматическим контролем статуса", "12", "75", "", "%"),
            ],
            "changes": [],
            "closure": None,
        },
        {
            "code": "DOCFLOW",
            "initiative_code": "INIT-DOC-26",
            "name": "Корпоративный документооборот и маршрут согласования решений",
            "description": (
                "Проект цифровизации маршрутов согласования, архива решений и приложений "
                "по служебным и проектным документам."
            ),
            "expected_effect": (
                "Сокращение бумажного документооборота и повышение прозрачности "
                "маршрута согласования решений."
            ),
            "risk_summary": (
                "Чувствительность к нормативным требованиям по хранению документов "
                "и зависимости от усиленной электронной подписи."
            ),
            "scope_summary": (
                "Маршруты согласования, архив решений, приложения к комитетным материалам, "
                "контроль сроков и цифровое закрытие бумажного контура."
            ),
            "budget_amount": money("12600000"),
            "currency": "RUB",
            "cost_center": "CC-ADM-06",
            "department": "Управление корпоративного документооборота",
            "start_date": days(-275),
            "end_date": days(-6),
            "status": "closed",
            "risk_level": "medium",
            "team": {
                "pm": "d.gusev@probank.local",
                "it": "k.rudnev@probank.local",
                "business": "m.belkina@probank.local",
                "finance": "s.morozova@probank.local",
                "office": "j.tarasova@probank.local",
                "delivery": "v.sokolova@probank.local",
            },
            "workstreams": [
                "электронному маршруту служебных записок",
                "архиву решений коллегиального органа",
                "подписанию документов усиленной ЭП",
                "переходу с бумажных приложений",
                "контролю сроков согласования",
                "итоговому закрытию программы внедрения",
            ],
            "opening_decision": {
                "committee_name": "Комитет по внутренней эффективности",
                "protocol_number": "КЭ-12/2025",
                "meeting_date": days(-262),
                "status": "approved",
                "summary": (
                    "Открыть проект и поручить административному блоку обеспечить "
                    "поэтапный перевод проектных приложений в электронный архив."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Светлана Морозова",
                    "comment": "Фактические затраты уложились в лимит.",
                    "reviewed_at": days(-258),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Марина Белкина",
                    "comment": "Проект достиг целевых показателей по скорости согласования.",
                    "reviewed_at": days(-257),
                },
                "project_office": {
                    "status": "approved",
                    "reviewer": "Юлия Тарасова",
                    "comment": "Проект закрыт, результаты переданы в операционный контур.",
                    "reviewed_at": days(-5),
                },
            },
            "risks": [
                {
                    "title": "Зависимость от сервиса усиленной электронной подписи",
                    "description": "Сбой сервиса ЭП влияет на сроки согласования приложений и решений.",
                    "probability": "medium",
                    "impact": "medium",
                    "status": "mitigated",
                    "mitigation_plan": "Подготовлен резервный маршрут подписания и регламент эскалации.",
                    "owner_name": "Кирилл Руднев",
                },
                {
                    "title": "Сопротивление переходу с бумажных приложений",
                    "description": "Часть подразделений продолжает дублировать согласование вне системы.",
                    "probability": "low",
                    "impact": "medium",
                    "status": "closed",
                    "mitigation_plan": "Введен нормативный запрет на бумажные приложения и проведено обучение.",
                    "owner_name": "Юлия Тарасова",
                },
            ],
            "effect_metrics": [
                ("Средний срок маршрута согласования", "7.5", "3.5", "3.7", "раб. дней"),
                ("Доля бумажных приложений", "82", "5", "6", "%"),
            ],
            "changes": [],
            "closure": {
                "status": "closed",
                "actual_end_date": days(-4),
                "actual_budget_amount": money("12380000"),
                "actual_effect": (
                    "Маршрут согласования переведен в электронный контур, архив решений "
                    "используется как единый источник приложений и протоколов."
                ),
                "result_summary": (
                    "Проект закрыт, целевые показатели по отказу от бумажных приложений достигнуты."
                ),
                "lessons_learned": (
                    "На старте проекта важно фиксировать нормативные ограничения и план обучения пользователей."
                ),
                "decision": {
                    "committee_name": "Комитет по внутренней эффективности",
                    "protocol_number": "КЭ-06/2026",
                    "meeting_date": days(-3),
                    "status": "approved",
                    "summary": (
                        "Утвердить закрытие проекта и поручить административному блоку "
                        "поддерживать единый архив решений как обязательный контур хранения."
                    ),
                },
            },
        },
        {
            "code": "BUDAPI",
            "initiative_code": "INIT-BGT-26",
            "name": "API-интеграция с системой бюджетирования",
            "description": (
                "Проект интеграции ProBank с системой бюджетирования для передачи лимитов, "
                "статей бюджета и статусов согласований."
            ),
            "expected_effect": (
                "Снижение ручных финансовых сверок и ускорение подготовки материалов "
                "по бюджету проектов для коллегиальных органов."
            ),
            "risk_summary": (
                "Проект зависит от согласования формата бюджетных атрибутов и "
                "готовности внешнего API со стороны финансового контура."
            ),
            "scope_summary": (
                "API обмена лимитами, бюджетные статьи, согласование финансовых атрибутов, "
                "пакет выходов для проектного офиса."
            ),
            "budget_amount": money("9400000"),
            "currency": "RUB",
            "cost_center": "CC-FIN-08",
            "department": "Финансовый департамент",
            "start_date": days(-62),
            "end_date": days(205),
            "status": "office_review",
            "risk_level": "medium",
            "team": {
                "pm": "i.belova@probank.local",
                "it": "p.nesterov@probank.local",
                "business": "a.kiselev@probank.local",
                "finance": "e.drozdova@probank.local",
                "office": "r.efimov@probank.local",
                "delivery": "n.zaitseva@probank.local",
            },
            "workstreams": [
                "справочнику бюджетных статей",
                "API обмена лимитами CAPEX/OPEX",
                "согласованию формата финансовых атрибутов",
                "материалам для проектного офиса",
                "контролю синхронизации с бюджетным циклом",
                "подготовке первого интеграционного релиза",
            ],
            "opening_decision": {
                "committee_name": "Проектный комитет",
                "protocol_number": "ПК-11/2026",
                "meeting_date": days(10),
                "status": "pending",
                "summary": (
                    "Материалы по открытию проекта включены в повестку; поручить "
                    "финансовому департаменту уточнить формат обмена лимитами и CAPEX/OPEX."
                ),
            },
            "approvals": {
                "finance": {
                    "status": "approved",
                    "reviewer": "Екатерина Дроздова",
                    "comment": "Финансовый контур подтвердил состав атрибутов и бюджет проекта.",
                    "reviewed_at": days(-18),
                },
                "business": {
                    "status": "approved",
                    "reviewer": "Артем Киселев",
                    "comment": "Потребность в интеграции подтверждена.",
                    "reviewed_at": days(-16),
                },
                "project_office": {
                    "status": "in_review",
                    "reviewer": "Роман Ефимов",
                    "comment": "Проверяется полнота пакета материалов и дорожная карта поставки.",
                    "reviewed_at": days(-4),
                },
            },
            "risks": [
                {
                    "title": "Задержка выдачи внешнего API бюджетного контура",
                    "description": "Без стабильного API невозможна промышленная сверка лимитов и факта.",
                    "probability": "medium",
                    "impact": "high",
                    "status": "monitoring",
                    "mitigation_plan": "Согласовать временный CSV-маршрут и контрольный стенд интеграции.",
                    "owner_name": "Павел Нестеров",
                },
                {
                    "title": "Несовпадение справочников бюджетных статей",
                    "description": "Есть риск ручных доработок, если справочники не будут синхронизированы.",
                    "probability": "medium",
                    "impact": "medium",
                    "status": "open",
                    "mitigation_plan": "Зафиксировать мастер-справочник и таблицу соответствия атрибутов.",
                    "owner_name": "Екатерина Дроздова",
                },
            ],
            "effect_metrics": [
                ("Время подготовки финансового пакета на комитет", "3.5", "1.5", "", "дня"),
                ("Доля ручных сверок по бюджету проекта", "76", "15", "", "%"),
            ],
            "changes": [
                {
                    "code": "CHG-BUDAPI-1",
                    "title": "Включение обмена лимитами CAPEX в первый релиз",
                    "description": (
                        "Изменение требуется для более раннего подключения лимитов CAPEX "
                        "и сокращения ручных сверок на старте эксплуатации."
                    ),
                    "status": "draft",
                    "budget_delta": money("380000"),
                    "end_shift_days": 14,
                    "effect_note": "Добавлен эффект по сокращению ручной сверки лимитов CAPEX.",
                    "risk_note": "Повышается нагрузка на команду интеграции и финансовых аналитиков.",
                    "scope_note": "Расширен состав атрибутов первого релиза за счет CAPEX-лимитов.",
                    "decision": {
                        "committee_name": "Финансовый комитет",
                        "protocol_number": "ФК-05/2026",
                        "meeting_date": days(18),
                        "status": "pending",
                        "summary": (
                            "Материалы по изменению включены в повестку; поручить команде "
                            "уточнить сценарий сверки лимитов CAPEX и резерв по нагрузке."
                        ),
                    },
                },
            ],
            "closure": None,
        },
    ]

    return {
        "users": users,
        "initiatives": initiatives,
        "projects": projects,
    }


def _seed_users(user_specs, summary):
    users = {}
    for spec in user_specs:
        user = User.query.filter_by(email=spec["email"]).first()
        if user is None:
            user = User(email=spec["email"])
            db.session.add(user)
        user.full_name = spec["full_name"]
        user.role = spec["role"]
        users[spec["email"]] = user
    db.session.flush()
    return users


def _seed_initiatives(initiative_specs, user_map, summary):
    initiatives = {}
    for index, spec in enumerate(initiative_specs, start=1):
        initiative = Initiative(
            code=spec["code"],
            name=spec["name"],
            description=spec["description"],
            sponsor_name=spec["sponsor_name"],
            business_owner=spec["business_owner"],
            expected_budget=spec["expected_budget"],
            currency=spec["currency"],
            expected_effect=spec["expected_effect"],
            target_start_date=spec["target_start_date"],
            target_end_date=spec["target_end_date"],
            status=spec["status"],
            priority=spec["priority"],
            created_at=_dt_from_date(spec["target_start_date"], hour=10),
            updated_at=_dt_from_date(spec["decision"]["meeting_date"], hour=12),
        )
        db.session.add(initiative)
        db.session.flush()

        decision = _add_decision(
            entity_type="initiative",
            entity_id=initiative.id,
            decision_type="initiative",
            committee_name=spec["decision"]["committee_name"],
            protocol_number=spec["decision"]["protocol_number"],
            meeting_date=spec["decision"]["meeting_date"],
            status=spec["decision"]["status"],
            summary_text=spec["decision"]["summary"],
            actor=spec["decision"]["actor"],
        )
        summary["committee_decisions"] += 1
        _seed_initiative_assignment(initiative, spec, decision, user_map, summary, index)

        _add_audit(
            "initiative",
            initiative.id,
            "created",
            "Карточка инициативы заведена в демонстрационном контуре ProBank.",
            spec["decision"]["actor"],
            created_at=_dt_from_date(spec["target_start_date"], hour=11),
        )
        _add_audit(
            "initiative",
            initiative.id,
            "committee_decision",
            f"Зафиксировано решение коллегиального органа: {decision.status}.",
            spec["decision"]["actor"],
            created_at=_dt_from_date(spec["decision"]["meeting_date"], hour=15),
        )
        summary["audit_logs"] += 2

        _seed_initiative_attachments(initiative, spec, summary)
        initiatives[spec["code"]] = initiative

    return initiatives


def _seed_projects(project_specs, initiative_map, user_map, summary):
    projects = {}
    for index, spec in enumerate(project_specs, start=1):
        initiative = initiative_map[spec["initiative_code"]]
        project = Project(
            initiative_id=initiative.id,
            code=spec["code"],
            name=spec["name"],
            description=spec["description"],
            expected_effect=spec["expected_effect"],
            risk_summary=spec["risk_summary"],
            scope_summary=spec["scope_summary"],
            budget_amount=spec["budget_amount"],
            currency=spec["currency"],
            cost_center=spec["cost_center"],
            department=spec["department"],
            start_date=spec["start_date"],
            end_date=spec["end_date"],
            status=spec["status"],
            risk_level=spec["risk_level"],
            created_at=_dt_from_date(spec["start_date"], hour=10),
            updated_at=_dt_from_date(spec["start_date"] + timedelta(days=14), hour=18),
        )
        db.session.add(project)
        db.session.flush()

        ensure_project_approvals(project)
        db.session.flush()
        _apply_approval_statuses(project, spec["approvals"], summary)

        baseline = create_project_version(project, version_type="baseline")
        baseline.created_at = _dt_from_date(spec["start_date"] + timedelta(days=4), hour=10)
        summary["project_versions"] += 1

        for category, amount, description in _budget_template(project, spec):
            db.session.add(
                BudgetLine(
                    project_id=project.id,
                    category=category,
                    description=description,
                    amount=amount,
                    created_at=_dt_from_date(spec["start_date"] + timedelta(days=6), hour=11),
                )
            )
            summary["budget_lines"] += 1

        for metric_name, baseline_value, target_value, actual_value, unit in spec["effect_metrics"]:
            db.session.add(
                EffectMetric(
                    project_id=project.id,
                    metric_name=metric_name,
                    baseline_value=str(baseline_value),
                    target_value=str(target_value),
                    actual_value=str(actual_value or ""),
                    unit=unit,
                    created_at=_dt_from_date(spec["start_date"] + timedelta(days=7), hour=12),
                )
            )
            summary["effect_metrics"] += 1

        for risk in spec["risks"]:
            db.session.add(
                ProjectRisk(
                    project_id=project.id,
                    title=risk["title"],
                    description=risk["description"],
                    probability=risk["probability"],
                    impact=risk["impact"],
                    status=risk["status"],
                    mitigation_plan=risk["mitigation_plan"],
                    owner_name=risk["owner_name"],
                    created_at=_dt_from_date(spec["start_date"] + timedelta(days=8), hour=10),
                )
            )
            summary["risks"] += 1

        opening_decision = _add_decision(
            entity_type="project",
            entity_id=project.id,
            decision_type="project_open",
            committee_name=spec["opening_decision"]["committee_name"],
            protocol_number=spec["opening_decision"]["protocol_number"],
            meeting_date=spec["opening_decision"]["meeting_date"],
            status=spec["opening_decision"]["status"],
            summary_text=spec["opening_decision"]["summary"],
            actor=user_map[spec["team"]["office"]].full_name,
        )
        summary["committee_decisions"] += 1
        _seed_project_opening_assignment(project, spec, opening_decision, user_map, summary, index)

        _add_audit(
            "project",
            project.id,
            "created",
            f"Проект {project.code} добавлен в демонстрационный портфель ProBank.",
            user_map[spec["team"]["pm"]].full_name,
            created_at=_dt_from_date(spec["start_date"], hour=12),
        )
        _add_audit(
            "project",
            project.id,
            "opening_packet",
            "Сформирован пакет открытия проекта и набор обязательных согласований.",
            user_map[spec["team"]["office"]].full_name,
            created_at=_dt_from_date(spec["start_date"] + timedelta(days=5), hour=15),
        )
        _add_audit(
            "project",
            project.id,
            "committee_decision",
            f"Зафиксировано решение по открытию проекта: {opening_decision.status}.",
            user_map[spec["team"]["office"]].full_name,
            created_at=_dt_from_date(spec["opening_decision"]["meeting_date"], hour=16),
        )
        summary["audit_logs"] += 3

        _seed_project_opening_attachment(project, spec, user_map, summary)
        _seed_tasks(project, spec, user_map, summary, project_index=index)
        _seed_changes(project, spec, user_map, summary)
        _seed_closure(project, spec, user_map, summary)

        initiative.status = "closed" if project.status == "closed" else "project_created"
        projects[spec["code"]] = project

    return projects


def _seed_management_outputs_and_documents(initiative_map, project_map, summary):
    initiatives = list(initiative_map.values())
    projects = list(project_map.values())
    changes = [change for project in projects for change in project.change_requests]
    closures = [project.closure for project in projects if project.closure]

    before_outputs = ManagementOutput.query.count()
    before_documents = DocumentRecord.query.count()

    def latest_decision(entity_type, entity_id):
        return (
            CommitteeDecision.query.filter_by(entity_type=entity_type, entity_id=entity_id)
            .order_by(CommitteeDecision.created_at.desc(), CommitteeDecision.id.desc())
            .first()
        )

    for initiative in initiatives:
        decision = latest_decision("initiative", initiative.id)
        get_or_create_management_output(
            "initiative",
            "initiative",
            initiative.id,
            initiative_id=initiative.id,
            title=f"Рассмотрение инициативы {initiative.code}",
            status=decision.status if decision else initiative.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "seed_demo",
        )

    for project in projects:
        decision = latest_decision("project", project.id)
        get_or_create_management_output(
            "opening",
            "project",
            project.id,
            project_id=project.id,
            initiative_id=project.initiative_id,
            title=f"Открытие проекта {project.code}",
            status=decision.status if decision else project.status,
            committee_decision_id=decision.id if decision else None,
            created_by=decision.committee_name if decision else "seed_demo",
        )

    for change in changes:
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
            created_by=decision.committee_name if decision else "seed_demo",
        )

    for closure in closures:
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
            created_by=decision.committee_name if decision else "seed_demo",
        )

    entity_pairs = (
        [("initiative", initiative.id) for initiative in initiatives]
        + [("project", project.id) for project in projects]
        + [("change_request", change.id) for change in changes]
        + [("closure", closure.id) for closure in closures]
    )
    if entity_pairs:
        attachments = DocumentAttachment.query.filter(
            or_(
                *[
                    (DocumentAttachment.entity_type == entity_type)
                    & (DocumentAttachment.entity_id == entity_id)
                    for entity_type, entity_id in entity_pairs
                ]
            )
        ).all()
    else:
        attachments = []

    for attachment in attachments:
        project_id, initiative_id, output_type, output_id = _attachment_context(attachment)
        output_type = normalize_output_type(output_type)
        if output_type and output_id:
            attachment.related_output_type = output_type
            attachment.related_output_id = output_id
        inferred_type = infer_document_type(attachment.entity_type, attachment.group_key, output_type)
        if not attachment.document_type or attachment.document_type == "other":
            attachment.document_type = inferred_type
        attachment.document_status = attachment.document_status or "approved"
        attachment.version = attachment.version or "v1"
        attachment.title = attachment.title or attachment.original_name
        output = get_entity_output(attachment.entity_type, attachment.entity_id, output_type) if output_type else None
        record = ensure_document_record_for_attachment(
            attachment,
            document_type=attachment.document_type,
            status=attachment.document_status,
            version=attachment.version,
            title=attachment.title,
            project_id=project_id,
            initiative_id=initiative_id,
            related_output_type=output_type,
            related_output_id=output_id,
            output=output,
            created_by=attachment.uploaded_by,
        )
        if record.project_id is None and project_id:
            record.project_id = project_id
        if record.initiative_id is None and initiative_id:
            record.initiative_id = initiative_id
        if record.output_id is None and output:
            record.output_id = output.id

    db.session.flush()
    summary["management_outputs"] += ManagementOutput.query.count() - before_outputs
    summary["document_records"] += DocumentRecord.query.count() - before_documents


def _attachment_context(attachment):
    if attachment.entity_type == "initiative":
        return None, attachment.entity_id, "initiative", attachment.entity_id
    if attachment.entity_type == "project":
        project = Project.query.get(attachment.entity_id)
        return (
            project.id if project else None,
            project.initiative_id if project else None,
            "opening",
            attachment.entity_id,
        )
    if attachment.entity_type == "change_request":
        change = ChangeRequest.query.get(attachment.entity_id)
        return (
            change.project_id if change else None,
            change.project.initiative_id if change and change.project else None,
            "change",
            attachment.entity_id,
        )
    if attachment.entity_type == "closure":
        closure = ProjectClosure.query.get(attachment.entity_id)
        return (
            closure.project_id if closure else None,
            closure.project.initiative_id if closure and closure.project else None,
            "closure",
            attachment.entity_id,
        )
    if attachment.entity_type == "task":
        task = Task.query.get(attachment.entity_id)
        project = task.project if task else None
        return (
            project.id if project else None,
            project.initiative_id if project else None,
            None,
            None,
        )
    return None, None, None, None


def _seed_remarks(initiative_map, project_map, user_map, summary):
    before = Remark.query.count()
    projects = list(project_map.values())
    project_ids = {project.id for project in projects}
    initiatives = list(initiative_map.values())
    initiative_ids = {initiative.id for initiative in initiatives}
    role_users = {
        role: _first_user_by_role(user_map, role)
        for role in ("project_manager", "finance", "business", "project_office", "it_manager")
    }
    status_cycle = ["resolved", "in_progress", "new", "overdue", "resolved", "in_progress"]
    due_cycle = [None, 5, 9, -4, None, 2]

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
        output = get_entity_output(entity_type, entity_id, output_type) if output_type else None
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
        _add_audit(
            "remark",
            remark.id,
            "created",
            f"Создано замечание по разделу {section_key}.",
            author.full_name if author else "seed_demo",
            created_at=remark.created_at or datetime.utcnow(),
        )
        summary["audit_logs"] += 1

    for index, approval in enumerate(
        ProjectApproval.query.filter(ProjectApproval.project_id.in_(project_ids)).order_by(ProjectApproval.id).all(),
        start=1,
    ):
        if not approval.comment or not approval.project:
            continue
        status = "resolved" if approval.status == "approved" else status_cycle[index % len(status_cycle)]
        due_shift = due_cycle[index % len(due_cycle)]
        if status == "overdue":
            due_shift = -abs(due_shift or 3)
        add_remark(
            entity_type="project",
            entity_id=approval.project.id,
            project=approval.project,
            initiative=approval.project.initiative,
            output_type="opening",
            output_id=approval.project.id,
            section_key=approval.approval_type,
            author=role_users.get(approval.approval_type) or role_users.get("project_office"),
            assignee=role_users.get("project_manager") or role_users.get("project_office"),
            text=approval.comment,
            status=status,
            due_shift=due_shift,
            resolution="Отработано в пакете открытия проекта." if status == "resolved" else "",
        )

    decision_filters = [
        (CommitteeDecision.entity_type == "initiative") & CommitteeDecision.entity_id.in_(initiative_ids),
        (CommitteeDecision.entity_type == "project") & CommitteeDecision.entity_id.in_(project_ids),
    ]
    change_ids = {change.id for project in projects for change in project.change_requests}
    closure_ids = {project.closure.id for project in projects if project.closure}
    if change_ids:
        decision_filters.append(
            (CommitteeDecision.entity_type == "change_request")
            & CommitteeDecision.entity_id.in_(change_ids)
        )
    if closure_ids:
        decision_filters.append(
            (CommitteeDecision.entity_type == "closure")
            & CommitteeDecision.entity_id.in_(closure_ids)
        )

    for decision in CommitteeDecision.query.filter(
        or_(*decision_filters),
        CommitteeDecision.status.in_(["rework", "rejected"]),
    ).order_by(CommitteeDecision.id).all():
        project = None
        initiative = None
        output_type = None
        output_id = decision.entity_id
        if decision.entity_type == "initiative":
            initiative = initiative_map.get(next((item.code for item in initiatives if item.id == decision.entity_id), ""))
            output_type = "initiative"
        elif decision.entity_type == "project":
            project = next((item for item in projects if item.id == decision.entity_id), None)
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

    existing_statuses = {remark.status for remark in Remark.query.all()}
    missing_statuses = [
        status
        for status in ("new", "in_progress", "resolved", "rejected", "overdue")
        if status not in existing_statuses
    ]
    if missing_statuses:
        first_project = projects[0] if projects else None
        first_change = next((change for project in projects for change in project.change_requests), None)
        first_closure = next((project.closure for project in projects if project.closure), None)
        first_initiative = initiatives[0] if initiatives else None
        contexts = [
            ("project", first_project.id if first_project else None, first_project, first_project.initiative if first_project else None, "opening", first_project.id if first_project else None, "documents"),
            (
                "change_request",
                first_change.id if first_change else None,
                first_change.project if first_change else first_project,
                first_change.project.initiative if first_change and first_change.project else first_initiative,
                "change",
                first_change.id if first_change else None,
                "change",
            ),
            (
                "closure",
                first_closure.id if first_closure else None,
                first_closure.project if first_closure else first_project,
                first_closure.project.initiative if first_closure and first_closure.project else first_initiative,
                "closure",
                first_closure.id if first_closure else None,
                "closure",
            ),
            ("initiative", first_initiative.id if first_initiative else None, None, first_initiative, "initiative", first_initiative.id if first_initiative else None, "summary"),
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

    summary["remarks"] += Remark.query.count() - before


def _seed_tasks(project, spec, user_map, summary, project_index):
    scenario = _project_scenario(project, spec)
    tasks_data = _build_project_tasks(project, spec, scenario)
    created_tasks = []

    for item in tasks_data:
        assignee = user_map[item["assignee_email"]]
        task = Task(
            project_id=project.id,
            assignee_id=assignee.id,
            parent_task_id=created_tasks[item["parent_index"]].id if item["parent_index"] is not None else None,
            key=item["key"],
            title=item["title"],
            description=item["description"],
            type_=item["type_"],
            status=item["status"],
            priority=item["priority"],
            story_points=item["story_points"],
            estimated_cost=item["estimated_cost"],
            start_date=item["start_date"],
            due_date=item["due_date"],
            created_at=_dt_from_date(item["start_date"], hour=9),
            updated_at=_dt_from_date(item["due_date"], hour=17),
        )
        db.session.add(task)
        db.session.flush()
        created_tasks.append(task)
        summary["tasks"] += 1

        if item["status"] in {"review", "done"} and item["add_comment"]:
            author = assignee.full_name if item["status"] == "review" else user_map[spec["team"]["office"]].full_name
            db.session.add(
                TaskComment(
                    task_id=task.id,
                    author_name=author,
                    body=item["comment"],
                    created_at=_dt_from_date(item["due_date"] - timedelta(days=1), hour=16),
                )
            )
            summary["task_comments"] += 1

        if item["status"] in {"review", "done"} and item["attach_validation"]:
            _add_attachment(
                entity_type="task",
                entity_id=task.id,
                group_key="validation",
                original_name=f"{task.key}-подтверждение.md",
                body=(
                    f"# Подтверждение по задаче {task.key}\n\n"
                    f"Проект: {project.name}\n\n"
                    f"Задача: {task.title}\n\n"
                    f"Комментарий исполнителя: {item['comment']}\n"
                ),
                uploaded_by=author,
                uploaded_at=_dt_from_date(item["due_date"] - timedelta(days=1), hour=15),
                document_type="other",
                document_status="approved",
                project_id=project.id,
                initiative_id=project.initiative_id,
            )
            summary["attachments"] += 1

        if item["status"] == "review":
            _add_audit(
                "task",
                task.id,
                "validation_submitted",
                "Исполнитель передал результат на подтверждение контрольной точки.",
                assignee.full_name,
                created_at=_dt_from_date(item["due_date"] - timedelta(days=1), hour=18),
            )
            summary["audit_logs"] += 1
        elif item["status"] == "done":
            _add_audit(
                "task",
                task.id,
                "completed",
                "Контрольная точка подтверждена и задача закрыта.",
                user_map[spec["team"]["office"]].full_name,
                created_at=_dt_from_date(item["due_date"], hour=18),
            )
            summary["audit_logs"] += 1


def _seed_changes(project, spec, user_map, summary):
    current_actor = user_map[spec["team"]["office"]].full_name
    for index, change_spec in enumerate(spec["changes"], start=1):
        change_request = ChangeRequest(
            project_id=project.id,
            code=change_spec["code"],
            title=change_spec["title"],
            description=change_spec["description"],
            status=change_spec["status"],
            old_budget_amount=project.budget_amount,
            new_budget_amount=project.budget_amount + change_spec["budget_delta"],
            old_start_date=project.start_date,
            new_start_date=project.start_date,
            old_end_date=project.end_date,
            new_end_date=(project.end_date + timedelta(days=change_spec["end_shift_days"])) if project.end_date else None,
            old_effect=project.expected_effect,
            new_effect=f"{project.expected_effect} {change_spec['effect_note']}".strip(),
            old_risk_summary=project.risk_summary,
            new_risk_summary=f"{project.risk_summary} {change_spec['risk_note']}".strip(),
            old_scope_summary=project.scope_summary,
            new_scope_summary=f"{project.scope_summary} {change_spec['scope_note']}".strip(),
            created_at=_dt_from_date(change_spec["decision"]["meeting_date"] - timedelta(days=10), hour=11),
            updated_at=_dt_from_date(change_spec["decision"]["meeting_date"], hour=13),
        )
        db.session.add(change_request)
        db.session.flush()
        summary["change_requests"] += 1

        decision = _add_decision(
            entity_type="change_request",
            entity_id=change_request.id,
            decision_type="change",
            committee_name=change_spec["decision"]["committee_name"],
            protocol_number=change_spec["decision"]["protocol_number"],
            meeting_date=change_spec["decision"]["meeting_date"],
            status=change_spec["decision"]["status"],
            summary_text=change_spec["decision"]["summary"],
            actor=current_actor,
        )
        summary["committee_decisions"] += 1
        _seed_change_assignment(project, change_request, change_spec, decision, user_map, summary, index)

        _add_attachment(
            entity_type="change_request",
            entity_id=change_request.id,
            group_key=None,
            original_name=f"{change_request.code}-материалы.md",
            body=(
                f"# Пакет материалов по изменению {change_request.code}\n\n"
                f"Проект: {project.name}\n\n"
                f"Изменение: {change_request.title}\n\n"
                f"Основание: {change_request.description}\n\n"
                f"Новый бюджет: {change_request.new_budget_amount} {project.currency}\n"
            ),
            uploaded_by=current_actor,
            uploaded_at=_dt_from_date(change_spec["decision"]["meeting_date"] - timedelta(days=2), hour=10),
            document_type="change",
            document_status="review" if change_request.status in {"draft", "review"} else "approved",
            title=f"Материалы по изменению {change_request.code}",
            related_output_type="change",
            related_output_id=change_request.id,
            project_id=project.id,
            initiative_id=project.initiative_id,
        )
        summary["attachments"] += 1

        _add_audit(
            "change_request",
            change_request.id,
            "created",
            f"Сформирован пакет материалов по изменению {change_request.code}.",
            current_actor,
            created_at=_dt_from_date(change_spec["decision"]["meeting_date"] - timedelta(days=9), hour=12),
        )
        _add_audit(
            "change_request",
            change_request.id,
            "committee_decision",
            f"По изменению зафиксировано решение: {decision.status}.",
            current_actor,
            created_at=_dt_from_date(change_spec["decision"]["meeting_date"], hour=16),
        )
        summary["audit_logs"] += 2

        if change_spec["status"] == "implemented":
            project.budget_amount = change_request.new_budget_amount
            project.end_date = change_request.new_end_date
            project.expected_effect = change_request.new_effect
            project.risk_summary = change_request.new_risk_summary
            project.scope_summary = change_request.new_scope_summary
            version = create_project_version(
                project,
                version_type="change",
                change_request_id=change_request.id,
            )
            version.created_at = _dt_from_date(change_spec["decision"]["meeting_date"] + timedelta(days=1), hour=10)
            summary["project_versions"] += 1
            _add_audit(
                "project",
                project.id,
                "changed",
                f"Применено изменение {change_request.code} к проекту {project.code}.",
                current_actor,
                created_at=_dt_from_date(change_spec["decision"]["meeting_date"] + timedelta(days=1), hour=14),
            )
            summary["audit_logs"] += 1


def _seed_closure(project, spec, user_map, summary):
    closure_spec = spec.get("closure")
    if not closure_spec:
        return

    closure = ProjectClosure(
        project_id=project.id,
        status=closure_spec["status"],
        actual_start_date=project.start_date,
        actual_end_date=closure_spec["actual_end_date"],
        actual_budget_amount=closure_spec["actual_budget_amount"],
        actual_effect=closure_spec["actual_effect"],
        result_summary=closure_spec["result_summary"],
        lessons_learned=closure_spec["lessons_learned"],
        created_at=_dt_from_date(closure_spec["actual_end_date"] - timedelta(days=12), hour=10),
        updated_at=_dt_from_date(closure_spec["actual_end_date"], hour=16),
    )
    db.session.add(closure)
    db.session.flush()
    summary["closures"] += 1

    decision = _add_decision(
        entity_type="closure",
        entity_id=closure.id,
        decision_type="closure",
        committee_name=closure_spec["decision"]["committee_name"],
        protocol_number=closure_spec["decision"]["protocol_number"],
        meeting_date=closure_spec["decision"]["meeting_date"],
        status=closure_spec["decision"]["status"],
        summary_text=closure_spec["decision"]["summary"],
        actor=user_map[spec["team"]["office"]].full_name,
    )
    summary["committee_decisions"] += 1
    _seed_closure_assignment(project, closure, closure_spec, decision, user_map, summary)

    _add_attachment(
        entity_type="closure",
        entity_id=closure.id,
        group_key=None,
        original_name=f"{project.code}-закрытие.md",
        body=(
            f"# Материалы по закрытию проекта {project.code}\n\n"
            f"Проект: {project.name}\n\n"
            f"Результат: {closure.result_summary}\n\n"
            f"Фактический бюджет: {closure.actual_budget_amount} {project.currency}\n"
        ),
        uploaded_by=user_map[spec["team"]["office"]].full_name,
        uploaded_at=_dt_from_date(closure_spec["actual_end_date"] - timedelta(days=3), hour=10),
        document_type="closure",
        document_status="approved" if closure.status == "closed" else "review",
        title=f"Материалы по закрытию {project.code}",
        related_output_type="closure",
        related_output_id=closure.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
    )
    summary["attachments"] += 1

    _add_audit(
        "closure",
        closure.id,
        "saved",
        f"Подготовлена карточка закрытия проекта {project.code}.",
        user_map[spec["team"]["office"]].full_name,
        created_at=_dt_from_date(closure_spec["actual_end_date"] - timedelta(days=10), hour=12),
    )
    _add_audit(
        "closure",
        closure.id,
        "committee_decision",
        f"Зафиксировано решение по закрытию проекта: {decision.status}.",
        user_map[spec["team"]["office"]].full_name,
        created_at=_dt_from_date(closure_spec["decision"]["meeting_date"], hour=15),
    )
    _add_audit(
        "project",
        project.id,
        "closure_updated",
        f"Проект {project.code} переведен в статус закрытого после решения комитета.",
        user_map[spec["team"]["office"]].full_name,
        created_at=_dt_from_date(closure_spec["decision"]["meeting_date"], hour=17),
    )
    summary["audit_logs"] += 3


def _seed_initiative_assignment(initiative, spec, decision, user_map, summary, seed_index):
    titles = [
        "Подготовить уточнённый расчёт эффекта",
        "Уточнить целевые метрики инициативы",
        "Согласовать ресурсный план пилота",
        "Подготовить материалы к повторному рассмотрению",
        "Зафиксировать дорожную карту следующего этапа",
    ]
    roles = ["project_office", "business", "finance", "project_office", "business"]
    status_cycle = ["completed", "in_progress", "new", "completed", "overdue", "in_progress", "removed"]
    role = roles[(seed_index - 1) % len(roles)]
    status = status_cycle[(seed_index - 1) % len(status_cycle)]
    assignee = _first_user_by_role(user_map, role)
    due_date, completed_at = _assignment_dates(decision.meeting_date, status, seed_index)
    _create_seed_assignment(
        decision=decision,
        project=None,
        initiative=initiative,
        related_output_type="initiative",
        related_output_id=initiative.id,
        title=titles[(seed_index - 1) % len(titles)],
        description=(
            f"Исполнить поручение по инициативе {initiative.code}: "
            f"{decision.summary or 'уточнить ожидаемый эффект, сроки и комплект материалов.'}"
        ),
        assignee=assignee,
        assignee_role=role,
        due_date=due_date,
        status=status,
        priority="high" if status in {"overdue", "in_progress"} else "medium",
        created_by=spec["decision"]["actor"],
        resolution_note=_assignment_resolution_note(status, initiative.code),
        completed_at=completed_at,
        completed_by=assignee.full_name if assignee and status == "completed" else "",
        summary=summary,
    )


def _seed_project_opening_assignment(project, spec, decision, user_map, summary, seed_index):
    titles = [
        "Актуализировать паспорт проекта с учетом замечаний",
        "Доработать ресурсный план по ИТ-команде",
        "Согласовать архитектурное решение с проектным офисом",
        "Обеспечить подтверждение контрольной точки по релизу",
        "Подготовить материалы к повторному рассмотрению",
    ]
    if project.status == "closed":
        status = "completed"
    elif project.status in {"internal_review", "office_review", "committee_review"}:
        status = "overdue" if seed_index % 2 == 0 else "in_progress"
    elif spec["changes"]:
        status = "in_progress"
    else:
        status = "completed" if seed_index % 2 else "new"
    role = ["project_manager", "project_office", "it_manager", "finance", "business"][(seed_index - 1) % 5]
    assignee = _project_team_member(user_map, spec["team"], role)
    due_date, completed_at = _assignment_dates(decision.meeting_date, status, seed_index + 2)
    _create_seed_assignment(
        decision=decision,
        project=project,
        initiative=project.initiative,
        related_output_type="project_open",
        related_output_id=project.id,
        title=titles[(seed_index - 1) % len(titles)],
        description=(
            f"Исполнить поручение по открытию проекта {project.code}: "
            f"{decision.summary or 'уточнить пакет открытия, состав работ и замечания к старту проекта.'}"
        ),
        assignee=assignee,
        assignee_role=role,
        due_date=due_date,
        status=status,
        priority="critical" if status == "overdue" else "high",
        created_by=user_map[spec["team"]["office"]].full_name,
        resolution_note=_assignment_resolution_note(status, project.code),
        completed_at=completed_at,
        completed_by=assignee.full_name if assignee and status == "completed" else "",
        summary=summary,
    )


def _seed_change_assignment(project, change_request, change_spec, decision, user_map, summary, seed_index):
    titles = [
        "Подготовить материалы к повторному рассмотрению",
        "Уточнить влияние изменения на сроки релиза",
        "Согласовать обновлённый бюджет изменения",
        "Актуализировать сравнение версий проекта",
    ]
    status_map = {
        "implemented": "completed",
        "approved": "completed",
        "draft": "in_progress" if seed_index % 2 else "overdue",
        "review": "overdue" if seed_index % 2 else "in_progress",
        "rejected": "removed",
    }
    role = ["project_office", "project_manager", "finance", "it_manager"][(seed_index - 1) % 4]
    status = status_map.get(change_spec["status"], "new")
    assignee = _first_user_by_role(user_map, role)
    due_date, completed_at = _assignment_dates(decision.meeting_date, status, seed_index + 5)
    _create_seed_assignment(
        decision=decision,
        project=project,
        initiative=project.initiative,
        related_output_type="change_request",
        related_output_id=change_request.id,
        title=titles[(seed_index - 1) % len(titles)],
        description=(
            f"Исполнить поручение по изменению {change_request.code}: "
            f"{decision.summary or 'уточнить финансовые, сроковые и архитектурные параметры изменения.'}"
        ),
        assignee=assignee,
        assignee_role=role,
        due_date=due_date,
        status=status,
        priority="critical" if status == "overdue" else "high",
        created_by=_first_user_by_role(user_map, "project_office").full_name if _first_user_by_role(user_map, "project_office") else "system",
        resolution_note=_assignment_resolution_note(status, change_request.code),
        completed_at=completed_at,
        completed_by=assignee.full_name if assignee and status == "completed" else "",
        summary=summary,
    )


def _seed_closure_assignment(project, closure, closure_spec, decision, user_map, summary):
    status = "completed" if closure.status == "closed" else "in_progress"
    assignee = _first_user_by_role(user_map, "project_office")
    due_date, completed_at = _assignment_dates(decision.meeting_date, status, 11)
    _create_seed_assignment(
        decision=decision,
        project=project,
        initiative=project.initiative,
        related_output_type="closure",
        related_output_id=closure.id,
        title="Подготовить подтверждение эффекта по итогам закрытия",
        description=(
            f"Исполнить поручение по закрытию проекта {project.code}: "
            f"{decision.summary or 'зафиксировать итоговые результаты, подтверждение эффекта и передачу в операционный контур.'}"
        ),
        assignee=assignee,
        assignee_role="project_office",
        due_date=due_date,
        status=status,
        priority="medium",
        created_by=assignee.full_name if assignee else "system",
        resolution_note=_assignment_resolution_note(status, project.code),
        completed_at=completed_at,
        completed_by=assignee.full_name if assignee and status == "completed" else "",
        summary=summary,
    )


def _create_seed_assignment(
    *,
    decision,
    project,
    initiative,
    related_output_type,
    related_output_id,
    title,
    description,
    assignee,
    assignee_role,
    due_date,
    status,
    priority,
    created_by,
    resolution_note,
    completed_at,
    completed_by,
    summary,
):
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
        created_by=created_by,
        source="seed_demo",
        resolution_note=resolution_note,
        sort_order=_next_assignment_sort_order(decision.id),
        completed_at=completed_at,
        completed_by=completed_by,
        verification_status="accepted" if status == "completed" else "",
        created_at=_dt_from_date((decision.meeting_date or date.today()) + timedelta(days=1), hour=10),
        updated_at=completed_at or _dt_from_date(due_date or decision.meeting_date or date.today(), hour=16),
    )
    db.session.add(assignment)
    db.session.flush()
    summary["committee_assignments"] += 1

    _add_audit(
        "committee_assignment",
        assignment.id,
        "created",
        f"Создано поручение: {assignment.title}.",
        created_by,
        created_at=_dt_from_date((decision.meeting_date or date.today()) + timedelta(days=1), hour=11),
    )
    summary["audit_logs"] += 1

    if status == "completed":
        _add_audit(
            "committee_assignment",
            assignment.id,
            "completed",
            f"Поручение исполнено в срок по контексту {project.code if project else initiative.code}.",
            completed_by or created_by,
            created_at=completed_at or _dt_from_date(due_date or date.today(), hour=17),
        )
        summary["audit_logs"] += 1
    elif status == "overdue":
        _add_audit(
            "committee_assignment",
            assignment.id,
            "overdue",
            "Поручение находится на контроле с истекшим сроком исполнения.",
            created_by,
            created_at=_dt_from_date(due_date or date.today(), hour=18),
        )
        summary["audit_logs"] += 1
    elif status == "removed":
        _add_audit(
            "committee_assignment",
            assignment.id,
            "removed_from_control",
            "Поручение снято с контроля после фиксации решения по контексту исполнения.",
            created_by,
            created_at=_dt_from_date(due_date or date.today(), hour=18),
        )
        summary["audit_logs"] += 1


def _assignment_dates(meeting_date, status, seed_offset):
    base_date = meeting_date or date.today()
    if status == "completed":
        due_date = base_date + timedelta(days=7 + (seed_offset % 4) * 3)
        return due_date, _dt_from_date(due_date - timedelta(days=1), hour=17)
    if status == "overdue":
        due_date = min(date.today() - timedelta(days=2 + seed_offset), base_date + timedelta(days=10))
        return due_date, None
    if status == "removed":
        due_date = base_date + timedelta(days=12 + seed_offset)
        return due_date, None
    due_date = max(date.today() + timedelta(days=3 + seed_offset % 6), base_date + timedelta(days=8))
    return due_date, None


def _assignment_resolution_note(status, code):
    if status == "completed":
        return f"Результат исполнения по контексту {code} зафиксирован и подтвержден проектным офисом."
    if status == "overdue":
        return f"По контексту {code} требуется эскалация сроков и дополнительный контроль исполнения."
    if status == "removed":
        return f"По контексту {code} поручение снято с контроля после уточнения управленческого решения."
    if status == "in_progress":
        return f"Работа по контексту {code} продолжается, материалы находятся в подготовке."
    return ""


def _project_team_member(user_map, team_map, role):
    team_key = _role_to_team_key(role)
    if team_key in team_map:
        user = user_map.get(team_map[team_key])
        if user is not None:
            return user
    return _first_user_by_role(user_map, role)


def _role_to_team_key(role):
    return {
        "project_manager": "pm",
        "it_manager": "it",
        "business": "business",
        "finance": "finance",
        "project_office": "office",
        "participant": "delivery",
    }.get(role, "office")


def _first_user_by_role(user_map, role):
    for user in user_map.values():
        if user.role == role:
            return user
    return next(iter(user_map.values()), None)


def _next_assignment_sort_order(decision_id):
    current = (
        db.session.query(db.func.max(CommitteeAssignment.sort_order))
        .filter_by(committee_decision_id=decision_id)
        .scalar()
        or 0
    )
    return int(current) + 1


def _seed_initiative_attachments(initiative, spec, summary):
    specs = [
        (
            "budget",
            f"{initiative.code}-бюджет.md",
            (
                f"# Бюджет инициативы {initiative.code}\n\n"
                f"Инициатива: {initiative.name}\n\n"
                f"Плановый бюджет: {initiative.expected_budget} {initiative.currency}\n"
            ),
        ),
        (
            "resources",
            f"{initiative.code}-ресурсы.md",
            (
                f"# Ресурсный контур {initiative.code}\n\n"
                "Проектный офис, бизнес-команда и ИТ-команда участвуют в подготовке инициативы.\n"
            ),
        ),
        (
            "effects",
            f"{initiative.code}-эффекты.md",
            (
                f"# Эффекты по инициативе {initiative.code}\n\n"
                f"{initiative.expected_effect}\n"
            ),
        ),
        (
            "payback",
            f"{initiative.code}-окупаемость.md",
            (
                f"# Оценка окупаемости {initiative.code}\n\n"
                "Черновой расчет подготовлен для демонстрации финансовой вкладки и может "
                "быть заменен интеграцией с бюджетным контуром.\n"
            ),
        ),
    ]
    for group_key, original_name, body in specs:
        _add_attachment(
            entity_type="initiative",
            entity_id=initiative.id,
            group_key=group_key,
            original_name=original_name,
            body=body,
            uploaded_by=spec["decision"]["actor"],
            uploaded_at=_dt_from_date(spec["decision"]["meeting_date"] - timedelta(days=1), hour=10),
            document_type=infer_document_type("initiative", group_key, "initiative"),
            document_status="approved" if initiative.status in {"approved", "project_created", "closed"} else "review",
            title=original_name.removesuffix(".md"),
            related_output_type="initiative",
            related_output_id=initiative.id,
            initiative_id=initiative.id,
        )
        summary["attachments"] += 1


def _seed_project_opening_attachment(project, spec, user_map, summary):
    _add_attachment(
        entity_type="project",
        entity_id=project.id,
        group_key="project_opening",
        original_name=f"{project.code}-открытие.md",
        body=(
            f"# Открытие проекта {project.code}\n\n"
            f"Проект: {project.name}\n\n"
            f"Подразделение: {project.department}\n\n"
            f"Бюджет: {project.budget_amount} {project.currency}\n\n"
            f"Состав работ: {project.scope_summary}\n"
        ),
        uploaded_by=user_map[spec["team"]["office"]].full_name,
        uploaded_at=_dt_from_date(spec["opening_decision"]["meeting_date"] - timedelta(days=2), hour=10),
        document_type="opening",
        document_status="approved" if spec["opening_decision"]["status"] == "approved" else "review",
        title=f"Пакет открытия {project.code}",
        related_output_type="opening",
        related_output_id=project.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
    )
    summary["attachments"] += 1


def _budget_template(project, spec):
    total = project.budget_amount
    return [
        (
            "Разработка и интеграция",
            percent(total, "0.55"),
            f"Разработка и интеграционные работы по контуру {project.code}.",
        ),
        (
            "Лицензии и инфраструктура",
            percent(total, "0.25"),
            f"Лицензии, стенды и инфраструктурные сервисы для проекта {project.code}.",
        ),
        (
            "Резерв по рискам и запуску",
            total - percent(total, "0.55") - percent(total, "0.25"),
            f"Резерв на замечания, опытную эксплуатацию и запуск проекта {project.code}.",
        ),
    ]


def _apply_approval_statuses(project, approvals_spec, summary):
    for approval in project.approvals:
        item = approvals_spec.get(approval.approval_type)
        if not item:
            continue
        approval.status = item["status"]
        approval.reviewer_name = item["reviewer"]
        approval.comment = item["comment"]
        approval.reviewed_at = _dt_from_date(item["reviewed_at"], hour=13) if item["reviewed_at"] else None
        approval.created_at = _dt_from_date(project.start_date + timedelta(days=2), hour=9)
        approval.updated_at = (
            _dt_from_date(item["reviewed_at"], hour=13)
            if item["reviewed_at"]
            else _dt_from_date(project.start_date + timedelta(days=20), hour=12)
        )
        summary["approvals"] += 1


def _project_scenario(project, spec):
    if project.status == "closed":
        return "closed"
    if any(item["status"] in {"draft", "review", "approved"} for item in spec["changes"]):
        return "changing"
    if project.status in {"internal_review", "office_review", "committee_review"}:
        return "opening"
    return "active"


def _build_project_tasks(project, spec, scenario):
    team = spec["team"]
    focuses = spec["workstreams"]
    key_prefix = project.code

    template = {
        "active": [
            ("epic", "in_progress", "high", "pm", -72, 90, None, 13, False, False),
            ("task", "done", "high", "business", -66, -38, 0, 5, True, False),
            ("task", "review", "high", "it", -31, 6, 0, 8, True, True),
            ("task", "in_progress", "critical", "delivery", -24, -3, 0, 8, False, False),
            ("story", "in_progress", "medium", "office", -15, 20, None, 5, False, False),
            ("task", "todo", "medium", "finance", 4, 36, 4, 3, False, False),
            ("task", "todo", "high", "pm", 10, 58, 4, 5, False, False),
        ],
        "changing": [
            ("epic", "in_progress", "high", "pm", -78, 96, None, 13, False, False),
            ("task", "done", "high", "business", -70, -41, 0, 5, True, False),
            ("task", "review", "critical", "it", -26, 4, 0, 8, True, True),
            ("task", "in_progress", "critical", "delivery", -18, -5, 0, 8, False, False),
            ("story", "review", "high", "office", -12, 7, None, 5, True, True),
            ("task", "todo", "medium", "finance", 2, 30, 4, 3, False, False),
            ("task", "todo", "high", "pm", 8, 49, 4, 5, False, False),
        ],
        "opening": [
            ("epic", "in_progress", "high", "pm", -25, 55, None, 8, False, False),
            ("task", "review", "high", "business", -16, -2, 0, 5, True, True),
            ("task", "in_progress", "critical", "it", -10, 5, 0, 8, False, False),
            ("task", "todo", "high", "delivery", -3, 14, 0, 5, False, False),
            ("story", "todo", "medium", "office", 2, 18, None, 3, False, False),
            ("task", "todo", "medium", "finance", 6, 28, 4, 3, False, False),
            ("task", "todo", "medium", "pm", 9, 40, 4, 5, False, False),
        ],
        "closed": [
            ("epic", "done", "high", "pm", -180, -20, None, 13, True, False),
            ("task", "done", "high", "business", -168, -74, 0, 5, True, False),
            ("task", "done", "high", "it", -154, -56, 0, 8, True, True),
            ("task", "done", "medium", "delivery", -138, -44, 0, 8, True, False),
            ("story", "done", "medium", "office", -126, -32, None, 5, True, False),
            ("task", "done", "medium", "finance", -108, -21, 4, 3, True, False),
            ("task", "done", "medium", "pm", -96, -14, 4, 5, True, False),
        ],
    }[scenario]

    titles = [
        f"Контур работ по {project.name}",
        f"Уточнить бизнес-требования по {focuses[0]}",
        f"Согласовать архитектурное решение по {focuses[1]}",
        f"Реализовать изменения по {focuses[2]}",
        f"Подготовить пакет материалов по {focuses[3]}",
        f"Зафиксировать показатели по {focuses[4]}",
        f"Подготовить запуск по {focuses[5]}",
    ]
    descriptions = [
        f"Эпик объединяет ключевые работы по проекту {project.code}.",
        f"Собрать бизнес-требования и согласовать ожидаемый результат по направлению {focuses[0]}.",
        f"Подготовить архитектурное решение и согласовать зависимости по направлению {focuses[1]}.",
        f"Организовать поставку изменений и контроль внешних зависимостей по {focuses[2]}.",
        f"Собрать пакет материалов, замечаний и поручений по направлению {focuses[3]}.",
        f"Подготовить метрики, контроль качества и аналитическую фиксацию по {focuses[4]}.",
        f"Согласовать календарный план запуска и эксплуатационный контур по {focuses[5]}.",
    ]
    comments = [
        "",
        "Результаты уточнены, материалы приложены к карточке контрольной точки.",
        "Пакет архитектурных материалов загружен, требуется подтверждение контрольной точки.",
        "",
        "Карточка выхода обновлена, можно передавать пакет на подтверждение.",
        "",
        "",
    ]

    tasks = []
    for index, item in enumerate(template, start=1):
        type_, status, priority, role_key, start_offset, due_offset, parent_index, story_points, add_comment, attach_validation = item
        start_date = project.start_date + timedelta(days=max(start_offset, 0)) if project.start_date and start_offset >= 0 else date.today() + timedelta(days=start_offset)
        if project.start_date and start_offset < 0 and scenario == "closed":
            start_date = project.start_date + timedelta(days=index * 8)
        elif project.start_date and start_offset < 0 and scenario != "closed":
            start_date = max(project.start_date, date.today() + timedelta(days=start_offset))
        due_date = date.today() + timedelta(days=due_offset)
        if scenario == "closed":
            due_date = project.start_date + timedelta(days=30 + index * 12)
        tasks.append(
            {
                "key": f"{key_prefix}-{index}",
                "title": titles[index - 1],
                "description": descriptions[index - 1],
                "type_": type_,
                "status": status,
                "priority": priority,
                "assignee_email": team[role_key],
                "story_points": story_points,
                "estimated_cost": money(str(story_points * 38000)),
                "start_date": start_date,
                "due_date": due_date,
                "parent_index": parent_index,
                "add_comment": add_comment,
                "attach_validation": attach_validation,
                "comment": comments[index - 1],
            }
        )
    return tasks


def _purge_existing_demo_slice(dataset):
    initiative_codes = {item["code"] for item in dataset["initiatives"]} | LEGACY_INITIATIVE_CODES
    project_codes = {item["code"] for item in dataset["projects"]} | LEGACY_PROJECT_CODES

    demo_projects = Project.query.filter(Project.code.in_(project_codes)).all()
    demo_initiatives = Initiative.query.filter(Initiative.code.in_(initiative_codes)).all()

    project_ids = {item.id for item in demo_projects}
    initiative_ids = {item.id for item in demo_initiatives}
    task_ids = {task.id for project in demo_projects for task in project.tasks}
    change_ids = {change.id for project in demo_projects for change in project.change_requests}
    closure_ids = {project.closure.id for project in demo_projects if project.closure}
    decision_ids = {
        item.id
        for item in CommitteeDecision.query.filter(
            (
                (CommitteeDecision.entity_type == "project")
                & CommitteeDecision.entity_id.in_(project_ids)
            )
            | (
                (CommitteeDecision.entity_type == "initiative")
                & CommitteeDecision.entity_id.in_(initiative_ids)
            )
            | (
                (CommitteeDecision.entity_type == "change_request")
                & CommitteeDecision.entity_id.in_(change_ids)
            )
            | (
                (CommitteeDecision.entity_type == "closure")
                & CommitteeDecision.entity_id.in_(closure_ids)
            )
        ).all()
    }
    assignment_ids = {
        item.id
        for item in CommitteeAssignment.query.filter(
            (CommitteeAssignment.project_id.in_(project_ids))
            | (CommitteeAssignment.initiative_id.in_(initiative_ids))
            | (CommitteeAssignment.committee_decision_id.in_(decision_ids))
        ).all()
    }

    _delete_generic_payload("task", task_ids)
    _delete_generic_payload("change_request", change_ids)
    _delete_generic_payload("closure", closure_ids)
    _delete_generic_payload("project", project_ids)
    _delete_generic_payload("initiative", initiative_ids)
    if assignment_ids:
        AuditLog.query.filter(
            AuditLog.entity_type == "committee_assignment",
            AuditLog.entity_id.in_(assignment_ids),
        ).delete(synchronize_session=False)
        CommitteeAssignment.query.filter(
            CommitteeAssignment.id.in_(assignment_ids)
        ).delete(synchronize_session=False)

    for project in demo_projects:
        db.session.delete(project)
    for initiative in demo_initiatives:
        db.session.delete(initiative)

    legacy_users = User.query.filter(User.email.in_(LEGACY_USER_EMAILS)).all()
    for user in legacy_users:
        db.session.delete(user)

    db.session.commit()


def _reset_all_data():
    upload_root = Path(current_app.config["UPLOAD_DIR"])
    if upload_root.exists():
        shutil.rmtree(upload_root)
    upload_root.mkdir(parents=True, exist_ok=True)
    db.session.remove()
    db.drop_all()
    db.session.remove()
    db.create_all()
    db.session.remove()


def _delete_generic_payload(entity_type, ids):
    if not ids:
        return

    output_query = ManagementOutput.query.filter(
        ManagementOutput.related_entity_type == entity_type,
        ManagementOutput.related_entity_id.in_(ids),
    )
    if entity_type == "project":
        output_query = ManagementOutput.query.filter(
            or_(
                (ManagementOutput.related_entity_type == entity_type)
                & ManagementOutput.related_entity_id.in_(ids),
                ManagementOutput.project_id.in_(ids),
            )
        )
    elif entity_type == "initiative":
        output_query = ManagementOutput.query.filter(
            or_(
                (ManagementOutput.related_entity_type == entity_type)
                & ManagementOutput.related_entity_id.in_(ids),
                ManagementOutput.initiative_id.in_(ids),
            )
        )
    output_ids = {item.id for item in output_query.all()}

    remark_query = Remark.query.filter(
        Remark.related_entity_type == entity_type,
        Remark.related_entity_id.in_(ids),
    )
    if entity_type == "project":
        remark_query = Remark.query.filter(
            or_(
                (Remark.related_entity_type == entity_type)
                & Remark.related_entity_id.in_(ids),
                Remark.project_id.in_(ids),
            )
        )
    elif entity_type == "initiative":
        remark_query = Remark.query.filter(
            or_(
                (Remark.related_entity_type == entity_type)
                & Remark.related_entity_id.in_(ids),
                Remark.initiative_id.in_(ids),
            )
        )
    remark_ids = {item.id for item in remark_query.all()}
    if remark_ids:
        AuditLog.query.filter(
            AuditLog.entity_type == "remark",
            AuditLog.entity_id.in_(remark_ids),
        ).delete(synchronize_session=False)
        Remark.query.filter(Remark.id.in_(remark_ids)).delete(synchronize_session=False)

    attachments = DocumentAttachment.query.filter(
        DocumentAttachment.entity_type == entity_type,
        DocumentAttachment.entity_id.in_(ids),
    ).all()
    attachment_ids = {attachment.id for attachment in attachments}
    for attachment in attachments:
        _delete_attachment_file(attachment)

    document_query = DocumentRecord.query.filter(
        DocumentRecord.related_entity_type == entity_type,
        DocumentRecord.related_entity_id.in_(ids),
    )
    if attachment_ids:
        document_query = DocumentRecord.query.filter(
            or_(
                (DocumentRecord.related_entity_type == entity_type)
                & DocumentRecord.related_entity_id.in_(ids),
                DocumentRecord.attachment_id.in_(attachment_ids),
            )
        )
    if output_ids:
        document_query = DocumentRecord.query.filter(
            or_(
                (DocumentRecord.related_entity_type == entity_type)
                & DocumentRecord.related_entity_id.in_(ids),
                DocumentRecord.output_id.in_(output_ids),
                DocumentRecord.attachment_id.in_(attachment_ids) if attachment_ids else False,
            )
        )
    document_query.delete(synchronize_session=False)

    DocumentAttachment.query.filter(
        DocumentAttachment.entity_type == entity_type,
        DocumentAttachment.entity_id.in_(ids),
    ).delete(synchronize_session=False)
    if output_ids:
        ManagementOutput.query.filter(ManagementOutput.id.in_(output_ids)).delete(
            synchronize_session=False
        )
    CommitteeDecision.query.filter(
        CommitteeDecision.entity_type == entity_type,
        CommitteeDecision.entity_id.in_(ids),
    ).delete(synchronize_session=False)
    AuditLog.query.filter(
        AuditLog.entity_type == entity_type,
        AuditLog.entity_id.in_(ids),
    ).delete(synchronize_session=False)


def _delete_attachment_file(attachment):
    file_path = (
        Path(current_app.config["UPLOAD_DIR"])
        / attachment.entity_type
        / str(attachment.entity_id)
        / attachment.stored_name
    )
    if file_path.exists():
        file_path.unlink()
    parent = file_path.parent
    if parent.exists() and not any(parent.iterdir()):
        parent.rmdir()


def _add_decision(
    entity_type,
    entity_id,
    decision_type,
    committee_name,
    protocol_number,
    meeting_date,
    status,
    summary_text,
    actor,
):
    decision = CommitteeDecision(
        entity_type=entity_type,
        entity_id=entity_id,
        decision_type=decision_type,
        committee_name=committee_name,
        protocol_number=protocol_number,
        meeting_date=meeting_date,
        status=status,
        summary=summary_text,
        created_at=_dt_from_date(meeting_date, hour=14),
    )
    db.session.add(decision)
    db.session.flush()
    return decision


def _add_audit(entity_type, entity_id, action, details, actor, created_at):
    db.session.add(
        AuditLog(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor=actor,
            details=details,
            created_at=created_at,
        )
    )


def _add_attachment(
    entity_type,
    entity_id,
    group_key,
    original_name,
    body,
    uploaded_by,
    uploaded_at,
    *,
    document_type=None,
    document_status="approved",
    version="v1",
    title=None,
    related_output_type=None,
    related_output_id=None,
    project_id=None,
    initiative_id=None,
):
    upload_root = Path(current_app.config["UPLOAD_DIR"])
    target_dir = upload_root / entity_type / str(entity_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(original_name).suffix or ".txt"
    stored_name = f"demo-{entity_type}-{entity_id}-{uuid4().hex[:10]}{suffix}"
    (target_dir / stored_name).write_text(body, encoding="utf-8")
    related_output_type = normalize_output_type(related_output_type)
    document_type = document_type or infer_document_type(entity_type, group_key, related_output_type)
    attachment = DocumentAttachment(
        entity_type=entity_type,
        entity_id=entity_id,
        group_key=group_key,
        document_type=document_type,
        document_status=document_status or "approved",
        version=version or "v1",
        title=title or original_name,
        related_output_type=related_output_type or None,
        related_output_id=related_output_id,
        original_name=original_name,
        stored_name=stored_name,
        uploaded_by=uploaded_by,
        uploaded_at=uploaded_at,
    )
    db.session.add(attachment)
    db.session.flush()
    ensure_document_record_for_attachment(
        attachment,
        document_type=document_type,
        status=document_status or "approved",
        version=version or "v1",
        title=title or original_name,
        project_id=project_id,
        initiative_id=initiative_id,
        related_output_type=related_output_type,
        related_output_id=related_output_id,
        created_by=uploaded_by,
    )


def _dt_from_date(value, hour=12):
    if value is None:
        return None
    return datetime.combine(value, time(hour=hour))


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"))


def percent(total, ratio):
    return (total * Decimal(str(ratio))).quantize(Decimal("0.01"))
