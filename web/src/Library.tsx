import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  ChevronRight,
  Clock3,
  ExternalLink,
  MessagesSquare,
  Pen,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  api,
  apiBase,
  Badge,
  bytes,
  Cite,
  date,
  Dialog,
  Empty,
  locator,
  Mark,
  time,
  transcriptionProgress,
  useApp,
  useLoad,
  type Lesson,
  type Citation,
  type Panel,
  type Source,
  type Fragment,
} from "./core";
import { Imports, Job } from "./Imports";

function sourceState(s: Source) {
  if (s.analysis_fallback) return "partial";
  return s.state === "succeeded" ? s.status : s.state;
}

function FileRow({ s }: { s: Source }) {
  const { open } = useApp();
  const progress = transcriptionProgress(s);
  return (
    <div className="line between">
      <button className="filename" onClick={() => open({ source: s.id })}>
        <Mark kind={s.kind} />
        <span>
          {s.name}
          <small>
            {s.kind.toUpperCase()} · {bytes(s.size)}{" "}
            {s.duration_ms && !progress ? " · " + time(s.duration_ms) : ""}
          </small>
          {progress}
        </span>
      </button>
      <Badge state={sourceState(s)} />
      <Job state={s.state} id={s.job_id} fallback={s.analysis_fallback} />
      {s.error && <small className="issue">{s.error}</small>}
    </div>
  );
}
export function Materials() {
  const { sources } = useApp();
  const [q, set] = useState("");
  const matches = sources.filter((s) =>
    s.name.toLowerCase().includes(q.toLowerCase()),
  );
  return (
    <>
      <input
        placeholder="Найти по названию файла"
        aria-label="Найти материал"
        type="search"
        value={q}
        onChange={(e) => set(e.target.value)}
      />
      {[false, true].map((mode) => {
        const list = matches.filter((s) => !!s.lesson_ids.length === mode);
        return (
          <section className="box" key={String(mode)}>
            <h2>
              {mode ? "На занятиях" : "Общие материалы курса"} · {list.length}
            </h2>
            {!list.length ? (
              <Empty>Здесь пока нет файлов</Empty>
            ) : (
              list.map((s) => <FileRow s={s} key={s.id} />)
            )}
          </section>
        );
      })}
    </>
  );
}
function Links({ s }: { s: Source }) {
  const { courses, course, run, refresh, open } = useApp();
  const [cid, set] = useState(course.id);
  const lessons = useLoad<Lesson[]>("/courses/" + cid + "/lessons?limit=500");
  return (
    <details>
      <summary>Изменить курс и привязки</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const ids = new FormData(e.currentTarget)
            .getAll("lesson")
            .map(Number);
          run(async () => {
            if (
              cid !== course.id &&
              !confirm(
                "Перенести файл в другой курс? Связанные ответы будут очищены.",
              )
            )
              return;
            await api("/sources/" + s.id + "/links", "PUT", {
              course_id: cid,
              lesson_ids: ids,
            });
            open(null);
            refresh();
          });
        }}
      >
        <select
          aria-label="Переместить в курс"
          value={cid}
          onChange={(e) => set(+e.target.value)}
        >
          {courses.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <small>
          {s.kind === "mp4"
            ? "Без отметок видео выделится в отдельное занятие."
            : "Снимите отметки, чтобы сделать документ общим."}
        </small>
        <div className="scroll">
          {lessons?.map((l) => (
            <label key={l.id} className="check">
              <input
                type="checkbox"
                name="lesson"
                value={l.id}
                defaultChecked={s.lesson_ids.includes(l.id)}
              />
              {date(l.day)} · {l.title}
            </label>
          ))}
        </div>
        <button>Сохранить связи</button>
      </form>
    </details>
  );
}
type Context = Fragment & { nearby: Fragment[] };
function Segments({ s, selected }: { s: Source; selected?: number }) {
  const { course, open, refresh, run, revision } = useApp();
  const [offset, setOffset] = useState(0);
  const ctx = useLoad<Context>(
    selected ? "/fragments/" + selected + "/context" : "",
    revision,
  );
  const rows = useLoad<Fragment[]>(
    selected ? "" : "/sources/" + s.id + "/fragments?limit=60&offset=" + offset,
    revision,
  );
  const list = selected ? ctx?.nearby : rows;
  const ref = useRef<HTMLVideoElement>(null);
  const url = apiBase + "/sources/" + s.id + "/content";
  const [err, setErr] = useState(false);
  const ms = ctx?.locator.start_ms;
  useEffect(() => {
    if (ms != null && ref.current) {
      ref.current.currentTime = ms / 1000;
      ref.current.play().catch(() => {
        if (ref.current?.error) setErr(true);
      });
    }
  }, [ms]);
  return (
    <>
      {s.kind === "mp4" && (
        <video
          controls
          playsInline
          src={url}
          ref={ref}
          onError={() => setErr(true)}
        />
      )}
      {s.kind === "pdf" && (
        <iframe
          key={ctx?.locator.page}
          title="Страница PDF"
          src={url + "#page=" + (ctx?.locator.page || 1)}
        />
      )}
      {err && (
        <p role="alert">
          Браузер не смог открыть запись. Откройте оригинал в другом плеере.
        </p>
      )}
      <div className="between">
        <a target="_blank" rel="noreferrer" href={url}>
          Открыть оригинал <ExternalLink size={14} />
        </a>
        {selected && (
          <button className="link" onClick={() => open({ source: s.id })}>
            Все фрагменты
          </button>
        )}
      </div>
      {s.status === "NO_SPEECH" && (
        <p>Речи нет. Для конспекта можно приложить текстовую расшифровку.</p>
      )}
      {s.error && <p role="alert">{s.error}</p>}
      {list?.map((f) => {
        const l = f.locator;
        const trusted =
          l.author_id &&
          course.trusted?.some(
            (t) => t.chat_id === l.chat_id && t.author_id === l.author_id,
          );
        return (
          <div
            className={"fragment " + (f.id === selected ? "highlight" : "")}
            key={f.id}
          >
            <div className="between">
              <button
                className="link"
                onClick={() => open({ source: s.id, fragment: f.id })}
              >
                {locator(l)}
              </button>
              {l.author_id &&
                !l.forwarded &&
                (trusted ? (
                  <small>
                    <ShieldCheck size={14} />
                    Доверенный автор
                  </small>
                ) : (
                  <button
                    className="thin"
                    onClick={() =>
                      run(async () => {
                        await api(
                          "/courses/" + course.id + "/trusted-authors",
                          "PUT",
                          { chat_id: l.chat_id, author_id: l.author_id },
                        );
                        refresh();
                      })
                    }
                  >
                    Доверять · {l.author_id}
                  </button>
                ))}
            </div>
            {l.type === "telegram" && (
              <small>
                {l.author_id || "Нет ID автора"} · Чат {l.chat_id}{" "}
                {l.forwarded ? " · Переслано" : ""}{" "}
                {l.reply_to ? " · Ответ на №" + l.reply_to : ""}{" "}
                {l.edited ? " · Правка " + l.revision : ""}{" "}
                {l.published &&
                  new Date(l.published).toLocaleString("ru-RU", {
                    timeZone: course.timezone,
                  })}
              </small>
            )}
            <div className="original">{f.text}</div>
          </div>
        );
      })}
      {!selected && (
        <div className="row">
          {offset > 0 && (
            <button onClick={() => setOffset(offset - 60)}>Предыдущие</button>
          )}
          {rows?.length === 60 && (
            <button onClick={() => setOffset(offset + 60)}>Следующие</button>
          )}
        </div>
      )}
    </>
  );
}
export function Reader({
  panel,
  children,
}: {
  panel: Panel;
  children: ReactNode;
}) {
  const { sources, open, run, refresh } = useApp();
  const s = sources.find((s) => s.id === panel.source);
  return (
    <Dialog
      drawer
      title={s?.name || "Источник недоступен"}
      close={() => open(null)}
    >
      {children}
      {s && (
        <>
          <div className="between">
            <Badge state={sourceState(s)} />
            <Job state={s.state} id={s.job_id} fallback={s.analysis_fallback} />
            <button
              className="link danger"
              onClick={() => {
                if (confirm("Удалить источник, его цитаты и связанные ответы?"))
                  run(async () => {
                    await api("/sources/" + s.id, "DELETE");
                    open(null);
                    refresh();
                  });
              }}
            >
              <Trash2 size={15} />
              Удалить
            </button>
          </div>
          {transcriptionProgress(s)}
          <Links s={s} />
          <Segments s={s} selected={panel.fragment} />
        </>
      )}
    </Dialog>
  );
}
function Edit({ lesson }: { lesson: Lesson }) {
  const { run, refresh } = useApp();
  return (
    <details>
      <summary>
        <Pen size={14} /> Изменить занятие
      </summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = Object.fromEntries(new FormData(form));
          run(async () => {
            await api("/lessons/" + lesson.id, "PATCH", {
              ...data,
              day: data.day || null,
              clock: data.clock || null,
            });
            refresh();
            form.closest("details")!.open = false;
          });
        }}
      >
        <div className="fields">
          <label>
            Название
            <input name="title" defaultValue={lesson.title} required />
          </label>
          <label>
            Тема
            <input name="topic" defaultValue={lesson.topic} />
          </label>
          <label>
            Дата занятия
            <input type="date" name="day" defaultValue={lesson.day || ""} />
          </label>
          <label>
            Время
            <input
              type="time"
              step="1"
              name="clock"
              defaultValue={lesson.clock || ""}
            />
          </label>
        </div>
        <button className="primary">Сохранить</button>
      </form>
    </details>
  );
}
function LessonPage({ id }: { id: number }) {
  const { go, select, tasks, revision } = useApp();
  const l = useLoad<Lesson & { sources: Source[]; summary: Citation[] }>(
    "/lessons/" + id,
    revision,
  );
  const related = tasks.filter((t) =>
    t.claims.some((c) =>
      c.evidence.some((e) => l?.sources.some((s) => s.id === e.source_id)),
    ),
  );
  return (
    <>
      <div className="between">
        <button className="link" onClick={() => go("Занятия")}>
          <ArrowLeft size={17} /> Все занятия
        </button>
        <button
          className="primary"
          onClick={() => {
            select([id]);
            go("Вопросы");
          }}
        >
          Вопрос по паре
        </button>
      </div>
      {l && (
        <>
          <section className="box">
            <small>
              {date(l.day, true)} {l.clock} · {l.basis}
            </small>
            <h2>{l.title}</h2>
            <p>{l.topic}</p>
            <Edit lesson={l} />
            {l.sources.map((s) => (
              <FileRow key={s.id} s={s} />
            ))}
          </section>
          <section className="box">
            <h2>Конспект и главы</h2>
            {l.summary.map((item) => (
              <Cite key={item.fragment_id} item={item} />
            ))}
            {!l.summary.length && (
              <p>
                {l.sources.some((s) => s.status === "NO_SPEECH")
                  ? "В записи нет речи. Добавьте расшифровку."
                  : "Фрагменты пока недоступны"}
              </p>
            )}
            {l.sources
              .filter((s) => s.kind === "mp4")
              .map((s) => (
                <details key={s.id}>
                  <summary>Плеер и расшифровка · {s.name}</summary>
                  <Segments s={s} />
                </details>
              ))}
          </section>
          {related.length > 0 && (
            <section className="box">
              <h2>Связанные задания</h2>
              {related.map((t) => (
                <button key={t.id} onClick={() => go("Задания")}>
                  {t.title}
                </button>
              ))}
            </section>
          )}
          <Imports lesson={id} />
        </>
      )}
    </>
  );
}
export function Lessons({ id }: { id: number }) {
  const { lessons, sources, selected, select, go } = useApp();
  if (id) return <LessonPage key={id} id={id} />;
  let month = "";
  return (
    <>
      <Imports />
      <div className="between">
        <h2>Лента занятий · {lessons.length}</h2>
        <button disabled={!selected.length} onClick={() => go("Вопросы")}>
          <MessagesSquare size={16} />
          Спросить по выбранным · {selected.length}
        </button>
      </div>
      {!lessons.length ? (
        <Empty>
          Выберите несколько записей. Даты и время появятся из названий файлов.
        </Empty>
      ) : (
        <div>
          {lessons.map((l, i) => {
            const next = l.day
              ? new Date(l.day + "T12:00:00").toLocaleDateString("ru-RU", {
                  month: "long",
                  year: "numeric",
                })
              : "Без даты";
            const heading = month !== next;
            month = next;
            const files = sources.filter((s) => l.source_ids.includes(s.id));
            const video = files.find((s) => s.kind === "mp4") || files[0];
            const duration = files.reduce(
              (sum, f) => sum + (f.duration_ms || 0),
              0,
            );
            return (
              <div key={l.id}>
                {heading && <h3 className="month">{month}</h3>}
                <div className="lesson">
                  <input
                    aria-label={"Выбрать " + l.title}
                    type="checkbox"
                    checked={selected.includes(l.id)}
                    onChange={(e) =>
                      select(
                        e.target.checked
                          ? [...selected, l.id]
                          : selected.filter((n) => n !== l.id),
                      )
                    }
                  />
                  <button
                    className="lessonButton"
                    onClick={() => go("Занятия", l.id)}
                  >
                    <span className="date">
                      {date(l.day)}
                      <small>{l.clock || "—"}</small>
                    </span>
                    <span className="grow">
                      <b>{l.title}</b>
                      <small>
                        № {i + 1} {l.topic && "· " + l.topic} · {files.length}{" "}
                        мат.{" "}
                        {duration > 0 && (
                          <>
                            <Clock3 size={13} />
                            {time(duration)}
                          </>
                        )}
                      </small>
                    </span>
                    {video && <Badge state={sourceState(video)} />}
                    <ChevronRight size={18} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
      <button onClick={() => go("Материалы")}>
        Общие материалы курса <ChevronRight size={16} />
      </button>
    </>
  );
}
