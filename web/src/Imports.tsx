import { useEffect, useId, useRef, useState } from "react";
import {
  Archive,
  CloudUpload,
  FilePlus2,
  FolderPlus,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  apiBase,
  Badge,
  bytes,
  Empty,
  label,
  message,
  transcriptionProgress,
  useApp,
  useLoad,
  type AudioPosition,
  type Lesson,
} from "./core";
import { ImportNotice } from "./Processing";

type Draft = {
  name: string;
  size: number;
  course_id?: number;
  lesson_id?: number;
  day?: string;
  clock?: string;
  title?: string;
  topic?: string;
  basis?: string;
  chat_id?: string;
  rule?: string;
  language?: string;
  customDate?: boolean;
};
type Item = Draft &
  AudioPosition & {
    id: number;
    state: string;
    received: number;
    reason?: string;
    job_id?: number;
    job_state?: string;
    step?: string;
    status?: string;
    error?: string;
    analysis_fallback?: boolean;
  };
type Batch = { id: number; items: Item[]; course_id: number | null };
type Rule = { id: number; course_id: number; pattern: string };

function transfer(
  id: number,
  item: Item,
  file: File,
  progress: (n: number) => void,
) {
  return new Promise<void>((ok, fail) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", apiBase + "/imports/" + id + "/items/" + item.id);
    xhr.timeout = 1800000;
    xhr.responseType = "json";
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable)
        progress(Math.floor((file.size * e.loaded) / e.total));
    };
    xhr.onload = () =>
      xhr.status === 202
        ? ok()
        : fail(new Error(xhr.response?.message || "Не удалось отправить файл"));
    xhr.ontimeout = xhr.onerror = () =>
      fail(new Error("Передача прервана. Выберите файл повторно"));
    const body = new FormData();
    body.append("file", file);
    xhr.send(body);
  });
}
function Options({
  row,
  edit,
  inbox,
}: {
  row: Draft;
  edit: (d: Partial<Draft>) => void;
  inbox: boolean;
}) {
  const { courses, course, lessons } = useApp();
  const other = useLoad<Lesson[]>(
    row.course_id && course.id !== row.course_id
      ? "/courses/" + row.course_id + "/lessons"
      : "",
  );
  return (
    <details>
      <summary>
        {row.name}{" "}
        <small>
          {row.day || "Без даты"} {row.clock} · {row.basis} ·{" "}
          {courses.find((c) => c.id === row.course_id)?.name || row.rule}
        </small>
      </summary>
      <div className="fields">
        {inbox && (
          <label>
            Курс
            <select
              value={row.course_id || ""}
              onChange={(e) =>
                edit({
                  course_id: +e.target.value || undefined,
                  lesson_id: undefined,
                })
              }
            >
              <option value="">По правилу</option>
              {courses.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Дата
          <input
            type="date"
            value={row.day || ""}
            onChange={(e) =>
              edit({ day: e.target.value || undefined, basis: "Вручную" })
            }
          />
        </label>
        <label>
          Начало
          <input
            type="time"
            step="1"
            value={row.clock || ""}
            onChange={(e) => edit({ clock: e.target.value || undefined })}
          />
        </label>
        <label>
          Название
          <input
            value={row.title || ""}
            placeholder={row.name}
            onChange={(e) => edit({ title: e.target.value })}
          />
        </label>
        <label>
          Тема
          <input
            value={row.topic || ""}
            onChange={(e) => edit({ topic: e.target.value })}
          />
        </label>
        <label>
          Связать с занятием
          <select
            value={row.lesson_id || ""}
            onChange={(e) => edit({ lesson_id: +e.target.value || undefined })}
          >
            <option value="">Автоматически</option>
            {(row.course_id === course.id ? lessons : other || []).map((l) => (
              <option key={l.id} value={l.id}>
                {l.title}
              </option>
            ))}
          </select>
        </label>
        {row.name.toLowerCase().endsWith(".zip") && (
          <label>
            ID чата для экспорта без номера
            <input
              placeholder="Отдельный чат"
              onChange={(e) => edit({ chat_id: e.target.value || undefined })}
            />
          </label>
        )}
      </div>
    </details>
  );
}
export function Job({
  id,
  state,
  fallback,
}: {
  id: number;
  state: string;
  fallback?: boolean;
}) {
  const { refresh, run, user } = useApp();
  const [busy, setBusy] = useState(false);
  const hint = useId();
  const reanalyze =
    state === "succeeded" && user.llm_provider === "openrouter" && fallback;
  if (!id || (state === "succeeded" && !reanalyze)) return null;
  const retry = reanalyze || state === "cancelled" || state === "failed";
  const action = (
    <button
      className="thin"
      disabled={busy}
      aria-describedby={reanalyze ? hint : undefined}
      onClick={() =>
        run(async () => {
          setBusy(true);
          try {
            await api(
              "/jobs/" + id + "/" + (retry ? "retry" : "cancel"),
              "POST",
            );
            refresh();
          } finally {
            setBusy(false);
          }
        })
      }
    >
      {reanalyze ? "Повторить анализ" : retry ? "Повторить" : "Отменить"}
    </button>
  );
  if (!reanalyze) return action;
  return (
    <div className="row">
      {action}
      <small id={hint} className="grow">
        Фрагменты текста снова отправятся в OpenRouter. Возможна плата за
        запросы.
      </small>
    </div>
  );
}
function state(i: Item) {
  if (i.analysis_fallback) return "partial";
  return i.state !== "accepted"
    ? i.state
    : i.status === "NO_SPEECH"
      ? "NO_SPEECH"
      : i.job_state || i.state;
}
function Queue({
  inbox,
  progress,
  retry,
}: {
  inbox: boolean;
  progress: Record<number, number>;
  retry?: (batch: number, item: Item, file: File) => void;
}) {
  const { course, courses, refresh, run, revision } = useApp();
  const [limit, more] = useState(10);
  const batches = useLoad<Batch[]>("/imports?limit=" + limit, revision);
  const visible = batches?.filter((b) =>
    inbox ? !b.course_id : b.course_id === course.id,
  );
  const uploading = (i: Item) =>
    progress[i.id] !== undefined && ["waiting", "failed"].includes(i.state);
  const displayState = (i: Item) => (uploading(i) ? "running" : state(i));
  const active = visible?.some((b) =>
    b.items.some((i) => ["queued", "running", "retry_wait"].includes(state(i))),
  );
  useEffect(() => {
    if (!active) return;
    const t = setInterval(refresh, 3400);
    return () => clearInterval(t);
  }, [active, refresh]);
  function assign(id: number, i: Item, cid: number) {
    run(async () => {
      await api("/imports/" + id + "/items/" + i.id + "/assign", "POST", {
        course_id: cid,
      });
      refresh();
    });
  }
  return (
    <>
      {visible?.map((b, index) => {
        const counts: Record<string, number> = {};
        for (const i of b.items) {
          const s = displayState(i);
          counts[s] = (counts[s] || 0) + 1;
        }
        return (
          <details className="box queue" key={b.id} open={index === 0}>
            <summary>
              Партия №{b.id} · {b.items.length}{" "}
              <small>
                {Object.entries(counts)
                  .map(([k, n]) => label(k) + " — " + n)
                  .join(" · ")}
              </small>
            </summary>
            <div className="scroll">
              {b.items.map((i) => (
                <div className="line between" key={i.id}>
                  <div className="grow">
                    {i.name}
                    <small>
                      {bytes(i.received || progress[i.id] || 0)} /{" "}
                      {bytes(i.size)}{" "}
                      {i.step && i.job_state === "running"
                        ? " · " + label(i.step)
                        : ""}
                    </small>
                    {transcriptionProgress(i)}
                    {!uploading(i) &&
                      (i.error || ["review", "failed"].includes(i.state)) && (
                        <small className="issue">{i.error || i.reason}</small>
                      )}
                  </div>
                  <Badge state={displayState(i)} />
                  {i.job_id && i.state === "accepted" && (
                    <Job
                      id={i.job_id}
                      state={i.job_state!}
                      fallback={i.analysis_fallback}
                    />
                  )}
                  {i.state === "review" && (
                    <select
                      aria-label="Назначить курс"
                      value=""
                      onChange={(e) => assign(b.id, i, +e.target.value)}
                    >
                      <option disabled value="">
                        Назначить курс
                      </option>
                      {courses.map((c) => (
                        <option value={c.id} key={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  )}
                  {retry && ["waiting", "failed"].includes(i.state) && (
                    <label className="picker">
                      Выбрать заново
                      <input
                        type="file"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          if (f) retry(b.id, i, f);
                        }}
                      />
                    </label>
                  )}
                </div>
              ))}
            </div>
          </details>
        );
      })}
      {batches?.length === limit && limit < 500 && (
        <button onClick={() => more(Math.min(limit + 20, 500))}>
          Предыдущие партии
        </button>
      )}
    </>
  );
}
export function Imports({
  inbox = false,
  lesson,
}: {
  inbox?: boolean;
  lesson?: number;
}) {
  const { course, courses, refresh, run, error, user } = useApp();
  const [draft, setDraft] = useState<Draft[]>([]),
    [busy, setBusy] = useState(false),
    [language, setLanguage] = useState("ru");
  const [progress, setProgress] = useState<Record<number, number>>({});
  const [problem, warn] = useState("");
  const input = useRef<HTMLInputElement>(null),
    folder = useRef<HTMLInputElement>(null),
    zip = useRef<HTMLInputElement>(null);
  const selected = useRef<File[]>([]);
  const cid = inbox ? null : course.id;
  function prepare(items: FileList | null) {
    if (!items?.length || busy) return;
    const files = Array.from(items).filter((f) => !f.name.startsWith("."));
    if (!files.length) return;
    warn("");
    run(async () => {
      setBusy(true);
      try {
        const options = files.map((f) => ({
          name: f.webkitRelativePath || f.name,
          size: f.size,
          lesson_id: lesson,
        }));
        const rows = await api<Draft[]>("/imports/preview", "POST", {
          course_id: cid,
          items: options,
        });
        setDraft(rows);
        selected.current = files;
      } finally {
        setBusy(false);
      }
    });
  }
  function retry(batch: number, item: Item, file: File) {
    run(async () => {
      if (file.name !== item.name.split("/").pop() || file.size !== item.size)
        throw Error("Выберите исходный файл");
      setBusy(true);
      warn("");
      setProgress({ [item.id]: 0 });
      try {
        await transfer(batch, item, file, (n) => setProgress({ [item.id]: n }));
      } finally {
        setBusy(false);
        setProgress({});
        refresh();
      }
    });
  }
  async function send() {
    setBusy(true);
    warn("");
    try {
      const batch = await api<Batch>("/imports", "POST", {
        course_id: cid,
        items: draft.map((row) => ({
          name: row.name,
          size: row.size,
          course_id: row.course_id,
          title: row.title,
          topic: row.topic,
          lesson_id: row.lesson_id,
          chat_id: row.chat_id,
          day: row.customDate ? row.day : undefined,
          clock: row.customDate ? row.clock : undefined,
          language,
        })),
      });
      setDraft([]);
      refresh();
      const issues: string[] = [];
      let pos = 0;
      async function next() {
        while (pos < batch.items.length) {
          const index = pos++,
            item = batch.items[index];
          try {
            await transfer(batch.id, item, selected.current[index], (n) =>
              setProgress((v) => ({ ...v, [item.id]: n })),
            );
          } catch (e) {
            issues.push(item.name + " · " + message(e));
          } finally {
            refresh();
          }
        }
      }
      await Promise.all([next(), next()]);
      await api("/imports/" + batch.id + "/complete", "POST");
      warn(issues.join(" • "));
      selected.current = [];
    } finally {
      setBusy(false);
      setProgress({});
      refresh();
    }
  }
  return (
    <>
      <div
        className="drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          prepare(e.dataTransfer.files);
        }}
      >
        <CloudUpload size={30} />
        <div className="grow">
          <h3>
            {busy
              ? "Подготовка и передача…"
              : lesson
                ? "Приложите материалы"
                : "Перетащите файлы сюда"}
          </h3>
          <small>
            До 100 файлов, 32 ГиБ · MP4 до 4 ГиБ, ZIP до 8 ГиБ, PDF до 64 МиБ,
            TXT / SRT / VTT до 8 МиБ
          </small>
          <small>
            Из ZIP-экспорта Telegram читаем только текст сообщений. Вложения,
            включая архивы, не распаковываем. Нужные документы загрузите
            отдельно.
          </small>
        </div>
        <div className="row">
          <input
            hidden
            type="file"
            ref={input}
            id="files"
            multiple
            accept=".txt,.srt,.vtt,.zip,.pdf,.mp4"
            onChange={(e) => {
              prepare(e.target.files);
              e.target.value = "";
            }}
          />
          <input
            hidden
            type="file"
            ref={folder}
            multiple
            {...{ webkitdirectory: "" }}
            onChange={(e) => {
              prepare(e.target.files);
              e.target.value = "";
            }}
          />
          <input
            hidden
            type="file"
            ref={zip}
            multiple
            accept=".zip"
            onChange={(e) => {
              prepare(e.target.files);
              e.target.value = "";
            }}
          />
          <button
            className="primary"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <FilePlus2 size={16} />
            Выбрать файлы
          </button>
          <button disabled={busy} onClick={() => folder.current?.click()}>
            <FolderPlus size={16} />
            Выбрать папку
          </button>
          <button disabled={busy} onClick={() => zip.current?.click()}>
            <Archive size={16} />
            Загрузить ZIP
          </button>
        </div>
      </div>
      <ImportNotice user={user} />
      {problem && <div role="alert">{problem}</div>}
      {draft.length > 0 && (
        <section className="box">
          <div className="between">
            <h2>Проверка файлов · {draft.length}</h2>
            <button
              className="icon"
              aria-label="Очистить список"
              onClick={() => setDraft([])}
            >
              <X />
            </button>
          </div>
          <div className="scroll">
            {draft.map((row, i) => (
              <Options
                key={i}
                row={row}
                inbox={inbox}
                edit={(patch) =>
                  setDraft(
                    draft.map((d, j) =>
                      i === j
                        ? {
                            ...d,
                            ...patch,
                            customDate:
                              d.customDate ||
                              "clock" in patch ||
                              "day" in patch,
                          }
                        : d,
                    ),
                  )
                }
              />
            ))}
          </div>
          <div className="row">
            {inbox && (
              <select
                aria-label="Общий курс"
                onChange={(e) => {
                  const id = +e.target.value;
                  if (id)
                    setDraft(
                      draft.map((row) => ({
                        ...row,
                        course_id: id,
                        lesson_id: undefined,
                      })),
                    );
                }}
              >
                <option value="">Назначить всем</option>
                {courses.map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            )}
            <select
              aria-label="Язык записи"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            >
              <option value="auto">Язык автоматически</option>
              <option value="ru">Русский</option>
              <option value="en">Английский</option>
            </select>
            <button
              disabled={busy}
              className="primary"
              onClick={() => send().catch(error)}
            >
              Загрузить
            </button>
          </div>
        </section>
      )}
      {!lesson && (
        <Queue
          inbox={inbox}
          progress={progress}
          retry={busy ? undefined : retry}
        />
      )}
    </>
  );
}
export function InboxPage() {
  const { courses, refresh, run, revision } = useApp();
  const rules = useLoad<Rule[]>("/rules", revision);
  return (
    <>
      <section className="box">
        <h2>Распределение по курсам</h2>
        <p>
          Укажите точное имя папки или код из названия файла. Если правило не
          найдено или подходят несколько курсов, файл останется здесь.
        </p>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            run(async () => {
              await api(
                "/rules",
                "POST",
                Object.fromEntries(new FormData(form)),
              );
              form.reset();
              refresh();
            });
          }}
        >
          <input
            aria-label="Папка или код"
            placeholder="Папка или код"
            name="pattern"
            required
          />
          <select aria-label="Курс" name="course_id">
            {courses.map((c) => (
              <option value={c.id} key={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <button>Добавить правило</button>
        </form>
        {rules?.map((r) => (
          <div key={r.id} className="line between">
            {r.pattern} → {courses.find((c) => c.id === r.course_id)?.name}
            <button
              aria-label="Удалить правило"
              className="icon"
              onClick={() =>
                run(async () => {
                  await api("/rules/" + r.id, "DELETE");
                  refresh();
                })
              }
            >
              <Trash2 size={16} />
            </button>
          </div>
        ))}
      </section>
      <h2>Нужно разобрать</h2>
      <Imports inbox />
      {!rules?.length && (
        <Empty>
          Пока нет правил. Выберите курс для каждого файла после загрузки.
        </Empty>
      )}
    </>
  );
}
