# LectureMind

LectureMind собирает лекции и переписку по предметам, находит дедлайны и отвечает на вопросы со ссылками на источники.

## Запуск

1. Установите Docker с Compose v2, Git и Make. Из корня проекта выполните `make up`.
2. Откройте [LectureMind](http://127.0.0.1:8080). Логин — `student`, пароль — `student-demo`.
3. Нажмите **«Примеры предметов» → «Добавить все предметы»** и подтвердите сроки в «Заданиях». Они появятся в календаре.

Базовый режим работает без ключа. Чтобы включить OpenRouter для всех предметов, задайте в `.env` рядом с [compose.yaml](compose.yaml) две переменные и повторите `make up`.
```dotenv
LM_LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=ваш_ключ
```

OpenRouter получает фрагменты текста, аудио и вопросы. Чтобы [распознавать речь локально в Whisper](docs/operations/runbook.md#локальная-расшифровка-с-openrouter), добавьте в `.env` строки `LM_LOCAL_MEDIA=asr` и `COMPOSE_FILE=compose.yaml:compose.whisper.yaml`, затем выполните `make up`. Проверка языковой модели — `make check-openrouter`.

Остановка с сохранением данных — `make down`. Для [локальных моделей](docs/operations/runbook.md#запуск-и-проверка) используйте `make up-ai` и `make down-ai` при `LM_LLM_PROVIDER=local`.

## Контрольные точки

| Этап | Результат | [Теги и SHA](docs/quality/raw/tags.txt) |
|---|---|---|
| [КТ-1](docs/reviews/cp1.md) | Требования, пользовательские истории и план | `cp1` |
| [КТ-2](docs/reviews/cp2.md) | Архитектура, база данных, API и импорт | `cp2` |
| [КТ-3](docs/reviews/cp3.md) | Интерфейс, обработка лекций и поиск с цитатами | `cp3` |
| [КТ-4](docs/reviews/cp4.md) | Испытания, развёртывание и [повторная приёмка](docs/acceptance/protocol.md) | `cp4`, `cp4-r2` |
