import { useState } from "react";
import { ListFilter, MessagesSquare, Plus, Send } from "lucide-react";
import {
  api,
  Badge,
  Cite,
  Empty,
  date,
  useApp,
  useLoad,
  type ResponseData,
} from "./core";
import { QuestionNotice } from "./Processing";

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
                ? ["OpenRouter", a.model].filter(Boolean).join(" · ")
                : "Локальная модель"}
            </small>
          )}
          {!a.generated && a.status === "answered" && (
            <small>По данным курса</small>
          )}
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
  const {
    user,
    course,
    lessons,
    tasks,
    selected,
    select,
    run,
    revision,
    refresh,
  } = useApp();
  const [question, write] = useState(""),
    [conversation, change] = useState<number>();
  const [chat, setChat] = useState(true),
    [busy, wait] = useState(false),
    [search, result] = useState<Turn>();
  const [hybrid, setHybrid] = useState(true);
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
    if (busy || !question.trim() || (scoped && !selected.length)) return;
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
          },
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
          <button aria-pressed={!chat} onClick={() => setChat(false)}>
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
            onChange={(e) => setHybrid(e.target.value === "hybrid")}
          >
            <option value="hybrid">Гибридный поиск</option>
            <option value="text">Текстовый поиск</option>
          </select>
        </div>
        {hybrid && <QuestionNotice user={user} />}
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
            disabled={busy || !question.trim() || (scoped && !selected.length)}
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
