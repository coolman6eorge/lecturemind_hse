import { useState } from "react";
import { ListFilter, MessagesSquare, Plus, Send } from "lucide-react";
import {
  api,
  Badge,
  Cite,
  Empty,
  date,
  message,
  useApp,
  useLoad,
  type ResponseData,
} from "./core";
type Turn = { question: string; response: ResponseData };
function Answer({ turn }: { turn: Turn }) {
  const a = turn.response;
  let n = 0;
  return (
    <article className="answer">
      <div className="bubble">{turn.question}</div>
      <div className="box">
        <div className="between">
          <Badge state={a.status} />
          {a.generated && (
            <small>
              {a.provider === "openrouter"
                ? "OpenRouter · " + a.model
                : "Локальная модель"}
            </small>
          )}
          {!a.generated &&
            a.provider !== "openrouter" &&
            a.status === "answered" && <small>По данным курса</small>}
        </div>
        <h3>
          {a.answer.replace(
            /(Подтверждённый срок )(\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2})?)/,
            (_, prefix, value) => prefix + date(value, true),
          )}
        </h3>
        {a.claims.map((c, i) => (
          <div className="claim" key={i}>
            {c.citations.some((e) => e.quote === c.text) ? null : (
              <p>{c.text}</p>
            )}
            {c.citations.map((e) => (
              <Cite key={e.fragment_id} item={e} n={++n} />
            ))}
          </div>
        ))}
        {a.warnings.map((w) => (
          <small key={w} className="warning">
            {w}
          </small>
        ))}
      </div>
    </article>
  );
}
export function Questions() {
  const { course, lessons, tasks, selected, select, run, revision, refresh } =
    useApp();
  const [question, write] = useState(""),
    [conversation, change] = useState<number>();
  const [chat, setChat] = useState(true),
    [busy, wait] = useState(false),
    [search, result] = useState<Turn>();
  const [hybrid, setHybrid] = useState(true);
  const [remote, setRemote] = useState(false);
  const [key, setKey] = useState("");
  const [model, setModel] = useState("openrouter/free");
  const [agreed, agree] = useState(false);
  const [checking, check] = useState(false);
  const [connection, report] = useState("");
  const external = remote && hybrid && chat;
  const validModel =
    /^(openrouter\/free|[a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+:free)$/.test(model);
  const validKey = /^[a-zA-Z0-9._-]{8,512}$/.test(key.trim());
  const enabled = validKey && validModel && agreed;

  function resetProvider() {
    setRemote(false);
    setKey("");
    report("");
    agree(false);
  }
  async function checkConnection() {
    check(true);
    report("");
    try {
      await api(
        "/openrouter/check",
        "POST",
        { model, external_consent: agreed },
        key.trim(),
      );
      report("Подключение работает. Модель выбрала контрольную цитату.");
    } catch (error) {
      report(message(error));
    } finally {
      check(false);
    }
  }
  const [scoped, restrict] = useState(!!selected.length);
  const archive = useLoad<{ id: number; question: string }[]>(
    "/courses/" + course.id + "/conversations",
    revision,
  );
  const turns = useLoad<Turn[]>(
    conversation ? "/conversations/" + conversation : "",
    revision,
  );
  const list = chat ? turns || [] : search ? [search] : [];
  function ask(form: HTMLFormElement) {
    if (
      busy ||
      checking ||
      !question.trim() ||
      (external && !enabled) ||
      (scoped && !selected.length)
    )
      return;
    run(async () => {
      const options = Object.fromEntries(new FormData(form));
      wait(true);
      try {
        const response = await api<ResponseData>(
          "/courses/" + course.id + (chat ? "/questions" : "/search"),
          "POST",
          {
            question,
            lesson_ids: scoped ? selected : undefined,
            conversation_id: chat ? conversation : undefined,
            mode: options.mode,
            day_from: options.from || undefined,
            day_to: options.to || undefined,
            topic: options.topic || undefined,
            assignment_id: Number(options.assignment) || undefined,
            include_general: !!options.general,
            ...(external
              ? { provider: "openrouter", model, external_consent: agreed }
              : {}),
          },
          external ? key.trim() : undefined,
        );
        if (chat) {
          change(response.conversation_id);
          refresh();
        } else result({ response, question });
        write("");
      } finally {
        wait(false);
      }
    });
  }
  return (
    <>
      <div className="between">
        <div className="row">
          <button aria-pressed={chat} onClick={() => setChat(true)}>
            Беседа
          </button>
          <button
            aria-pressed={!chat}
            onClick={() => {
              resetProvider();
              setChat(false);
            }}
          >
            Поиск
          </button>
        </div>
        <div className="row">
          {chat && (
            <select
              aria-label="История бесед"
              value={conversation || ""}
              onChange={(e) => change(+e.target.value || undefined)}
            >
              <option value="">История бесед</option>
              {archive?.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.question.slice(0, 56)}
                </option>
              ))}
            </select>
          )}
          <button
            onClick={() => {
              change(undefined);
              result(undefined);
              setChat(true);
            }}
          >
            <Plus size={16} />
            Новая беседа
          </button>
        </div>
      </div>
      <form
        className="box"
        onSubmit={(e) => {
          e.preventDefault();
          ask(e.currentTarget);
        }}
      >
        <div className="row">
          <button
            type="button"
            aria-pressed={!scoped}
            onClick={() => {
              restrict(false);
              select([]);
            }}
          >
            Весь курс
          </button>
          <button
            type="button"
            aria-pressed={scoped}
            onClick={() => restrict(true)}
          >
            {selected.length === 1 ? "Эта пара" : "Выбранные занятия"} ·{" "}
            {selected.length}
          </button>
          <select
            aria-label="Режим поиска"
            name="mode"
            onChange={(e) => {
              setHybrid(e.target.value === "hybrid");
              resetProvider();
            }}
          >
            <option value="hybrid">Гибридный поиск</option>
            <option value="text">Текстовый поиск</option>
          </select>
          {chat && hybrid && (
            <select
              aria-label="Провайдер LLM"
              disabled={checking || busy}
              value={remote ? "openrouter" : "local"}
              onChange={(e) => {
                resetProvider();
                setRemote(e.target.value === "openrouter");
              }}
            >
              <option value="local">Модель · локально</option>
              <option value="openrouter">OpenRouter</option>
            </select>
          )}
        </div>
        {external && (
          <div className="routerOptions">
            <div className="fields">
              <label>
                Ключ OpenRouter
                <input
                  autoComplete="off"
                  type="password"
                  maxLength={512}
                  value={key}
                  placeholder="Вставьте API-ключ"
                  disabled={checking || busy}
                  onChange={(e) => {
                    setKey(e.target.value);
                    report("");
                  }}
                />
              </label>
              <label>
                Бесплатная модель
                <input
                  value={model}
                  autoComplete="off"
                  maxLength={128}
                  disabled={checking || busy}
                  onChange={(e) => {
                    setModel(e.target.value.trim());
                    report("");
                  }}
                  aria-invalid={!validModel}
                />
              </label>
            </div>
            {key && !validKey && (
              <small role="alert">
                Проверьте длину и формат ключа OpenRouter.
              </small>
            )}
            {!validModel && (
              <small role="alert">
                Укажите openrouter/free или идентификатор вида
                автор/модель:free.
              </small>
            )}
            <small>
              Ключ хранится в памяти до выхода из раздела. Проверка отправляет
              только учебную фразу. Модель выбирает цитаты. Сроки и требования
              по конкретному заданию проверяются локально.
            </small>
            <label className="check">
              <input
                type="checkbox"
                checked={agreed}
                disabled={busy || checking}
                onChange={(e) => agree(e.target.checked)}
              />
              Разрешаю передавать в OpenRouter и провайдеру модели вопрос и до 8
              коротких цитат для каждого ответа в этом режиме.
            </label>
            <div className="row">
              <button
                type="button"
                disabled={!enabled || checking || busy}
                onClick={checkConnection}
              >
                {checking ? "Проверяем…" : "Проверить подключение"}
              </button>
              <button
                type="button"
                className="link"
                onClick={resetProvider}
                disabled={checking || busy}
              >
                Забыть ключ
              </button>
              {connection && (
                <small className="grow" role="status">
                  {connection}
                </small>
              )}
            </div>
          </div>
        )}
        {scoped && (
          <div className="scroll selector">
            {lessons.map((l) => (
              <label key={l.id} className="check">
                <input
                  type="checkbox"
                  checked={selected.includes(l.id)}
                  onChange={(e) =>
                    select(
                      e.target.checked
                        ? [...selected, l.id]
                        : selected.filter((id) => id !== l.id),
                    )
                  }
                />
                {date(l.day)} · {l.title}
              </label>
            ))}
          </div>
        )}
        <details>
          <summary>
            <ListFilter size={16} /> Фильтры
          </summary>
          <div className="fields">
            <label>
              С даты
              <input name="from" type="date" />
            </label>
            <label>
              По дату
              <input name="to" type="date" />
            </label>
            <label>
              Тема
              <input name="topic" />
            </label>
            <label>
              Задание
              <select name="assignment">
                <option value="">Все задания</option>
                {tasks.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.title}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="check">
            <input name="general" type="checkbox" />
            Добавить общие материалы к выборке
          </label>
        </details>
        <div className="compose">
          <textarea
            aria-label="Ваш вопрос"
            maxLength={500}
            rows={2}
            placeholder="Что нужно подготовить к защите?"
            value={question}
            onChange={(e) => write(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button
            className="primary"
            aria-label="Отправить"
            disabled={
              busy ||
              checking ||
              !question.trim() ||
              (scoped && !selected.length) ||
              (external && !enabled)
            }
          >
            <Send size={17} />
            {chat ? "Отправить" : "Найти"}
          </button>
        </div>
      </form>
      {chat && !list.length && !busy && (
        <div className="row">
          {[
            "Когда сдавать КТ-1?",
            "Что требуется для КТ-2?",
            lessons[0]?.topic
              ? "Что обсуждали по теме «" + lessons[0].topic + "»?"
              : "Куда отправлять КТ-1?",
          ].map((q) => (
            <button key={q} onClick={() => write(q)}>
              {q}
            </button>
          ))}
        </div>
      )}
      {busy && <p role="status">Ищем подтверждения в материалах…</p>}
      {list.length
        ? list
            .slice()
            .reverse()
            .map((t, i) => <Answer turn={t} key={i} />)
        : !busy && (
            <Empty>
              <MessagesSquare size={20} /> Ответы и ссылки на фрагменты появятся
              здесь
            </Empty>
          )}
    </>
  );
}
