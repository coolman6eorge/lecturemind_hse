# От требования до испытания

Владелец — автор проекта · КТ-4 · редакция 2.0 · локальные проверки 22.12.2026

[Цели](../product/brief.md), [истории](stories.md), [декомпозиция](backlog.md), [НФТ](nfr.md) и [контракт](../../api/openapi.json) связаны со схемами [D-02](../architecture/D-02.svg), [D-03](../architecture/D-03.svg) и [D-04](../architecture/D-04.svg). Путь API указан после /api/v1, id означает параметр нужного объекта. Для обратной сверки найдите AT из [протокола](../acceptance/protocol.md) или [ПСИ](../acceptance/psi.md) в таблице. Один тест может подтверждать несколько критериев. PASS означает измеренный технический результат в обозначенных там условиях, версии и границах. Кандидат cp4-r2 — `3eb551849c6f17af86185625c8962d89b733d868`. Независимое принятие и проверка людьми открыты.

|Цель|Критерий|НФТ|Компонент / контракт|Приёмка|Результат / версия|Статус|
|---|---|---|---|---|---|---|
|BR-003|US-001/AC-001|NFR-004, NFR-006|D-02 · Доступ · POST /courses|AT-001|[cp4-r2](../acceptance/protocol.md#at-001)|PASS|
|BR-003|US-001/AC-002|NFR-004, NFR-006|D-02 · Доступ · POST /courses|AT-006|[cp4-r2](../acceptance/protocol.md#at-006)|PASS|
|BR-002|US-002/AC-001|NFR-003, NFR-004, NFR-009|D-02 · Импорт · POST /courses/{id}/sources|AT-002|[cp4-r2](../acceptance/protocol.md#at-002)|PASS|
|BR-002|US-002/AC-002|NFR-003, NFR-004, NFR-009|D-02 · Импорт · POST /courses/{id}/sources|AT-004|[cp4-r2](../acceptance/protocol.md#at-004)|PASS|
|BR-002|US-002/AC-003|NFR-003, NFR-004, NFR-009|D-02 · Импорт · POST /courses/{id}/sources|AT-007|[cp4-r2](../acceptance/protocol.md#at-007)|PASS|
|BR-003|US-003/AC-001|NFR-002, NFR-011|D-02 · Документы · GET /fragments/{id}/context|AT-007|[cp4-r2](../acceptance/protocol.md#at-007)|PASS|
|BR-003|US-003/AC-002|NFR-002, NFR-011|D-02 · Документы · GET /fragments/{id}/context|AT-009|[cp4-r2](../acceptance/protocol.md#at-009)|PASS|
|BR-001|US-004/AC-001|NFR-002, NFR-013|D-02 · Медиа · GET /sources/{id}/content|AT-008|[cp4-r2](../acceptance/protocol.md#at-008)|PASS|
|BR-001|US-004/AC-002|NFR-002, NFR-013|D-02 · Медиа · GET /sources/{id}/content|AT-009|[cp4-r2](../acceptance/protocol.md#at-009)|PASS|
|BR-002|US-005/AC-001|NFR-004, NFR-009|D-02 · Задания · POST /claims/{id}/decisions|AT-003|[cp4-r2](../acceptance/protocol.md#at-003)|PASS|
|BR-002|US-005/AC-002|NFR-004, NFR-009|D-02 · Задания · POST /claims/{id}/decisions|AT-010|[cp4-r2](../acceptance/protocol.md#at-010)|PASS|
|BR-002|US-006/AC-001|NFR-003, NFR-009|D-02 · Конфликты · POST /conflicts/{id}/resolve|AT-005|[cp4-r2](../acceptance/protocol.md#at-005)|PASS|
|BR-002|US-006/AC-002|NFR-003, NFR-009|D-02 · Конфликты · POST /conflicts/{id}/resolve|AT-005|[cp4-r2](../acceptance/protocol.md#at-005)|PASS|
|BR-002|US-006/AC-003|NFR-003, NFR-009|D-02 · Конфликты · POST /conflicts/{id}/resolve|AT-005|[cp4-r2](../acceptance/protocol.md#at-005)|PASS|
|BR-003|US-007/AC-001|NFR-004, NFR-010, NFR-011, NFR-012|D-02 · Поиск · POST /courses/{id}/questions|AT-010|[cp4-r2](../acceptance/protocol.md#at-010)|PASS|
|BR-003|US-007/AC-002|NFR-004, NFR-010, NFR-011, NFR-012|D-02 · Поиск · POST /courses/{id}/questions|AT-011|[cp4-r2](../acceptance/protocol.md#at-011)|PASS|
|BR-003|US-007/AC-003|NFR-004, NFR-010, NFR-011, NFR-012|D-02 · Поиск · POST /courses/{id}/questions|AT-011|[cp4-r2](../acceptance/protocol.md#at-011)|PASS|
|BR-001|US-008/AC-001|NFR-001, NFR-002, NFR-003, NFR-005|D-02 · Очередь · GET /jobs/{id}|AT-012|[cp4-r2](../acceptance/protocol.md#at-012)|PASS|
|BR-001|US-008/AC-002|NFR-001, NFR-002, NFR-003, NFR-005|D-02 · Очередь · GET /jobs/{id}|AT-012|[cp4-r2](../acceptance/protocol.md#at-012)|PASS|
|BR-001|US-008/AC-003|NFR-001, NFR-002, NFR-003, NFR-005|D-02 · Очередь · GET /jobs/{id}|AT-021|[cp4-r2](../acceptance/protocol.md#at-021)|PASS|
|BR-003|US-009/AC-001|NFR-003, NFR-004, NFR-008|D-02 · Хранилище · DELETE /sources/{id}|AT-016|[cp4-r2](../acceptance/protocol.md#at-016)|PASS|
|BR-003|US-009/AC-002|NFR-003, NFR-004, NFR-008|D-02 · Хранилище · DELETE /sources/{id}|AT-006|[cp4-r2](../acceptance/protocol.md#at-006)|PASS|
|BR-001|US-010/AC-001|NFR-002, NFR-003, NFR-004, NFR-013|D-02 · Партии · POST /imports|AT-018|[cp4-r2](../acceptance/protocol.md#at-018)|PASS|
|BR-001|US-010/AC-002|NFR-002, NFR-003, NFR-004, NFR-013|D-02 · Партии · POST /imports|AT-019|[cp4-r2](../acceptance/protocol.md#at-019)|PASS|
|BR-001|US-010/AC-003|NFR-002, NFR-003, NFR-004, NFR-013|D-02 · Партии · POST /imports|AT-021|[cp4-r2](../acceptance/protocol.md#at-021)|PASS|
|BR-001|US-010/AC-004|NFR-002, NFR-003, NFR-004, NFR-013|D-02 · Партии · POST /imports|AT-009|[cp4-r2](../acceptance/protocol.md#at-009)|PASS|
|BR-001|US-011/AC-001|NFR-004, NFR-010, NFR-011, NFR-013|D-02 · Занятия · PATCH /lessons/{id}, POST /courses/{id}/search|AT-020|[cp4-r2](../acceptance/protocol.md#at-020)|PASS|
|BR-001|US-011/AC-002|NFR-004, NFR-010, NFR-011, NFR-013|D-02 · Занятия · PATCH /lessons/{id}, POST /courses/{id}/search|AT-022|[cp4-r2](../acceptance/protocol.md#at-022)|PASS|
|BR-001|US-011/AC-003|NFR-004, NFR-010, NFR-011, NFR-013|D-02 · Занятия · PATCH /lessons/{id}, POST /courses/{id}/search|AT-022|[cp4-r2](../acceptance/protocol.md#at-022)|PASS|

## Поперечные проверки

|Требование|История|Механизм|Контроль|Версия / статус|
|---|---|---|---|---|
|NFR-001|US-008|D-02 · GET /jobs/{id}|AT-013|[cp4-r2](../quality/report.md) · PASS|
|NFR-002|US-010|D-02 · лимиты импорта|AT-009|[cp4-r2](../quality/report.md) · PASS|
|NFR-003|US-008|D-02 · аренда|AT-012|[cp4-r2](../quality/report.md) · PASS|
|NFR-004|US-001|D-02 · авторизация|AT-006|[cp4-r2](../quality/report.md) · PASS|
|NFR-005|US-008|D-02 · /metrics|AT-013|[cp4-r2](../quality/report.md) · PASS|
|NFR-006|US-001|D-03 · миграции|AT-001|[cp4-r2](../quality/report.md) · PASS|
|NFR-007|US-008|D-04 · контроль качества|AT-001|[cp4-r2](../quality/report.md) · PASS|
|NFR-008|US-009|D-03 · резервирование|AT-015|[cp4-r2](../quality/report.md) · PASS|
|NFR-009|US-005|D-02 · извлечение дат|AT-017|[cp4-r2](../quality/report.md) · PASS|
|NFR-010|US-007|D-02 · индекс|AT-017|[cp4-r2](../quality/report.md) · PASS|
|NFR-011|US-007|D-02 · проверка ссылок|AT-017|[cp4-r2](../quality/report.md) · PASS|
|NFR-012|US-007|D-02 · отказ генератора|AT-011|[cp4-r2](../quality/report.md) · PASS|
|NFR-013|US-004|D-02 · распознавание|AT-017|[cp4-r2](../quality/report.md) · PASS|
|NFR-014|US-008|D-04 · выпуск|AT-014|[cp4-r2](../quality/report.md) · PASS|


## Как перейти от прогона к требованиям

|Проверка|Какие строки искать|
|---|---|
|[test_core](../../tests/test_core.py), [test_ingestion](../../tests/test_ingestion.py), [test_domain](../../tests/test_domain.py)|AT-002/004/007/009/010/018, распознавание форматов, автор, даты и речь|
|[test_workflows](../../tests/test_workflows.py), [два клиента](../acceptance/dates.py)|AT-003…007, 010…012, 016, 019…021, права, параллельность, версии, состав и канал сдачи|
|[test_ai](../../tests/test_ai.py), [test_evaluation](../../tests/test_evaluation.py), [живой прогон](../../evaluations/results/eval-3eb5518.json)|AT-008, 011, 017, 018, 022, разделение имитаций и живых вызовов|
|[Клиент](../../web/tests/app.test.tsx), [Chrome](../../scripts/browser.py), [HTTP](../acceptance/independent.py)|AT-001…010, 016, 018…020 и 022. Переходы к доказательствам, статусы задач и вёрстка|
|[test_gate](../../tests/test_gate.py), [качество](../quality/report.md), [CD](../quality/report.md#поставка)|AT-001, 014, 015, инструменты сборки, пороги и операции с данными|
|[Нагрузка](../quality/report.md#нагрузка), [обрыв и остановка](../quality/report.md#восстановление-очереди)|AT-012, 013, 021, длительность и границы восстановления|
