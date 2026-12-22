# REST LectureMind

Автор проекта · кандидат КТ-2 · API v1

Версия пути /api/v1. JSON в UTF-8. [Сгенерированные операции](../../api/openapi.json) и [исполняемый клиент](../../scripts/smoke.py). Клиенту нужен cookie lm. Он HttpOnly, SameSite Strict, срок 12 ч. Вход и выход локальные. Каждый ID проверяется заново по владельцу. Номер дня занятия хранится в зоне курса. Метки публикации имеют смещение, время сервера возвращается в ISO 8601. Дата срока без часов остаётся календарной.

```sh
url=http://127.0.0.1:8080/api/v1
jar=$(mktemp)
curl -fc "$jar" "$url/sessions" -H 'content-type: application/json' -d '{"login":"student","password":"student-demo"}'
curl -fb "$jar" "$url/courses" -H 'content-type: application/json' -d '{"name":"Семинар","semester":"осень 2026"}'
# Подставьте возвращённый id.
cid=1
curl -fb "$jar" "$url/courses/$cid/sources" -F file=@tests/fixtures/samples/01_telegram_json.zip
curl -fb "$jar" "$url/courses/$cid/assignments"
curl -fb "$jar" -X DELETE "$url/sessions/current"
```

POST sources возвращает 202 с source_id, job_id и url для polling (для общего архива batch_id). Ключ Idempotency-Key действует в пределах курса до удаления источника. Повтор с другим содержимым даёт 409. POST imports принимает items из name и size в байтах, необязательных day, clock, title, language, lesson_id, course_id. Предпросмотр через POST imports/preview. PUT multipart file по /imports/{batch}/items/{item} передаёт один файл. При обрыве повторить целиком с тем же ID. POST complete закрывает выбор. GET imports/{id} возвращает список со статусом приёма, job_state, step, error. У списка курсов, файлов, фрагментов, занятий и партий доступны limit 1–500 и offset от нуля. Сортировка по ID, для занятий по локальной дате и времени, для фрагментов по позиции.

[Лимиты](../requirements/nfr.md) проверяются на сервере. Ошибка содержит code, message, request_id. 401 означает отсутствие сессии, 404 скрывает в том числе чужой объект, 409 обозначает конфликт ключа или версии, 413 — размер, 415 — формат, 422 — ошибку входа, 429 — занято, 503 — недоступность БД, 507 — диск. Асинхронная ошибка читается из jobs. Код 206 доступен для Range при повторной авторизации.
