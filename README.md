# AutoProject

Flask-приложение для управления инициативами, проектами, задачами, согласованиями и проектными выходами. В проекте есть локальный AI-слой с `stub`-режимом и поддержкой Ollama для демонстрационных сценариев.

## Что есть в проекте

- управление инициативами и проектами;
- задачи, поручения и замечания;
- согласования, изменения и закрытие проектов;
- диаграмма Ганта;
- демонстрационные данные для быстрого старта.

## Стек

- Python 3.11+
- Flask
- Flask-SQLAlchemy
- Flask-WTF
- SQLite по умолчанию

## Быстрый старт

1. Создайте виртуальное окружение:

```powershell
python -m venv .venv
```

2. Активируйте его:

```powershell
.venv\Scripts\Activate.ps1
```

3. Установите зависимости:

```powershell
pip install -r requirements.txt
```

4. Подготовьте переменные окружения:

```powershell
Copy-Item .env.example .env
```

5. Запустите приложение:

```powershell
python run.py
```

После запуска приложение будет доступно по адресу `http://127.0.0.1:5000/`.

## Демо-данные

Проект умеет сам создавать базовые данные при старте. Для более полного демонстрационного наполнения можно выполнить:

```powershell
python seed_demo.py --reset
```

## Переменные окружения

См. файл `.env.example`.

Основные переменные:

- `SECRET_KEY` - секретный ключ Flask;
- `DATABASE_URL` - строка подключения к БД; если не задана, используется SQLite в `instance/bank_pms.db`;
- `AI_PROVIDER` - `stub` или `ollama`;
- `OLLAMA_BASE_URL` - адрес локального Ollama;
- `OLLAMA_MODEL` - имя модели Ollama.

## Что не должно попадать в GitHub

В репозиторий не включаются:

- `.env` и другие локальные env-файлы;
- содержимое `instance/` с локальной БД и загрузками;
- кэши, логи и IDE-настройки.

## Публикация в GitHub

Если репозиторий ещё не связан с удалённым origin:

```powershell
git add .
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<your-name>/<repo-name>.git
git push -u origin main
```

## Примечание

Файл `OTCHET.md` и папка `screenshots/` оставлены в репозитории как проектная документация и материалы для демонстрации.
