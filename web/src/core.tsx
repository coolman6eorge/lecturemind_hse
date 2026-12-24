import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  X,
  BookOpenText,
  MessageSquareText,
  Clapperboard,
  FileText,
  FileType2,
} from "lucide-react";

type Provider = "local" | "openrouter" | "off";
export type User = {
  login: string;
  id: number;
  demo: boolean;
  ai: boolean;
  llm_provider: Provider;
  llm_model: string | null;
  asr_provider: Provider;
  embedding_provider: Provider;
};
export type Course = {
  id: number;
  name: string;
  semester: string;
  timezone: string;
  trusted?: { chat_id: string; author_id: string }[];
};
export type Lesson = {
  id: number;
  day: string | null;
  clock: string | null;
  title: string;
  basis: string;
  topic: string;
  source_ids: number[];
};
export type AudioPosition = {
  offset_ms?: number | null;
  duration_ms?: number | null;
};
export type Source = AudioPosition & {
  id: number;
  name: string;
  status: string;
  size: number;
  lesson_ids: number[];
  kind: string;
  job_id: number;
  state: string;
  step: string;
  error?: string;
  analysis_fallback?: boolean;
};
export type Locator = {
  type: string;
  chat_id?: string;
  message_id?: number;
  author?: string;
  author_id?: string;
  published?: string;
  forwarded?: boolean;
  edited?: string;
  reply_to?: number;
  page?: number;
  start_ms?: number;
  revision?: number;
};
export type Citation = {
  source_id: number;
  fragment_id: number;
  quote: string;
  locator: Locator;
  name?: string;
  current?: boolean;
  trusted?: boolean;
};
export type Fragment = {
  id: number;
  source_id: number;
  text: string;
  locator: Locator;
  current: boolean;
};
export type Claim = {
  id: number;
  attribute: string;
  value: string | null;
  precision: string;
  reason: string;
  state: string;
  evidence: Citation[];
};
export type Task = {
  id: number;
  title: string;
  version: number;
  progress: string;
  claims: Claim[];
  deadline: string | null;
};
export type ResponseData = {
  status: string;
  answer: string;
  claims: { text: string; citations: Citation[] }[];
  warnings: string[];
  generated?: boolean;
  provider?: "local" | "openrouter";
  model?: string;
  conversation_id?: number;
};
export type Page =
  "Обзор" | "Занятия" | "Материалы" | "Вопросы" | "Задания" | "Входящие";
export type Panel = { source: number; fragment?: number };
export type Scope = {
  user: User;
  course: Course;
  courses: Course[];
  lessons: Lesson[];
  sources: Source[];
  tasks: Task[];
  revision: number;
  selected: number[];
  select: (ids: number[]) => void;
  go: (page: Page, id?: number) => void;
  open: (panel: Panel | null) => void;
  refresh: () => void;
  error: (e: unknown) => void;
  run: (fn: () => Promise<void>) => void;
};
export const Context = createContext<Scope | null>(null);
export const useApp = () => useContext(Context)!;
export const apiBase = "/api/v1";
export const message = (e: unknown) =>
  e instanceof Error ? e.message : "Не удалось выполнить действие";
export async function api<T>(
  url: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const res = await fetch(url.startsWith("/health") ? url : apiBase + url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    redirect: "error",
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(90000),
  });
  const result = await res.json();
  if (!res.ok) {
    if (res.status === 401 && url != "/sessions")
      window.dispatchEvent(new Event("session-ended"));
    throw new Error(result.message || "Ошибка сервера");
  }
  return result;
}
export function useLoad<T>(path: string, rev = 0) {
  const { error } = useApp();
  const [data, set] = useState<{ path: string; data: T }>();
  useEffect(() => {
    let alive = true;
    if (path)
      api<T>(path)
        .then((data) => {
          if (alive) set({ path, data });
        })
        .catch((e) => {
          if (alive) error(e);
        });
    return () => {
      alive = false;
    };
  }, [path, rev, error]);
  return data?.path === path ? data.data : undefined;
}
export const bytes = (n: number) =>
  n < 1024
    ? n + " Б"
    : n < 1048576
      ? (n / 1024).toFixed(1) + " КБ"
      : (n / 1048576).toFixed(1) + " МБ";
export function time(ms: number) {
  const s = Math.floor(ms / 1000);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
    .slice(s < 3600 ? 1 : 0)
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}
export function transcriptionProgress(
  file: AudioPosition & {
    step?: string;
    state: string;
    job_state?: string;
    kind?: string;
    name: string;
  },
) {
  const { offset_ms: offset, duration_ms: duration } = file;
  const state = file.job_state ?? file.state;
  if (
    file.step !== "parse" ||
    (file.kind ? file.kind !== "mp4" : !/\.mp4$/i.test(file.name)) ||
    offset == null ||
    !Number.isFinite(offset) ||
    offset < 0 ||
    (duration != null &&
      (!Number.isFinite(duration) || offset > duration || duration <= 0))
  )
    return null;
  const resume = offset > 0 && (state === "failed" || state === "cancelled");
  return (
    <small>
      Расшифровка · {time(offset)}
      {duration ? " из " + time(duration) : ""}
      {resume && ". При повторе продолжим с этой позиции."}
    </small>
  );
}
export function date(value: string | null, long = false) {
  if (!value) return "Без даты";
  return (
    new Date(value.slice(0, 10) + "T12:00:00").toLocaleDateString("ru-RU", {
      day: "numeric",
      month: long ? "long" : "short",
      ...(long ? { year: "numeric" } : {}),
    }) + (value.includes("T") ? " · " + value.slice(11, 16) : "")
  );
}
export const names: Record<string, string> = {
  succeeded: "Готово",
  partial: "Неполный анализ",
  ready: "Готово",
  validate: "Проверка",
  parse: "Разбор",
  index: "Индексация",
  extract: "Поиск заданий",
  verify: "Сверка",
  publish: "Сохранение",
  done: "Готово",
  review: "Нужно разобрать",
  waiting: "Ожидает передачи",
  accepted: "Принято",
  queued: "В очереди",
  duplicate: "Дубль",
  expanded: "Архив раскрыт",
  running: "В работе",
  retry_wait: "Ожидает повтора",
  failed: "Ошибка",
  cancelled: "Отменено",
  NO_SPEECH: "Нет речи",
  pending: "На проверке",
  confirmed: "Подтверждено",
  rejected: "Отклонено",
  superseded: "Заменено",
  deadline: "Срок",
  format: "Формат",
  channel: "Канал сдачи",
  requirement: "Требование",
  degraded: "Поиск по цитатам",
  conflict: "Расхождение",
  answered: "Ответ по курсу",
  insufficient_evidence: "Не хватает данных",
  deleted: "Удалено",
  confirm: "Подтверждение",
  reject: "Отклонение",
  correct: "Исправление",
};
export const label = (s: string) => names[s] || s;
export function Badge({ state }: { state: string }) {
  return <span className={"badge " + state}>{label(state)}</span>;
}
export function locator(l: Locator) {
  if (l.message_id)
    return (l.author || "Автор неизвестен") + " · №" + l.message_id;
  if (l.page) return "Страница " + l.page;
  if (l.start_ms != null) return time(l.start_ms);
  return "Фрагмент";
}
export function Mark({ kind }: { kind: string }) {
  const Icon =
    kind === "mp4"
      ? Clapperboard
      : kind === "telegram"
        ? MessageSquareText
        : kind === "pdf"
          ? FileType2
          : FileText;
  return (
    <span className={"mark " + kind}>
      <Icon size={20} />
    </span>
  );
}
export function Cite({ item, n }: { item: Citation; n?: number }) {
  const { open } = useApp();
  return (
    <button
      className="cite"
      data-fragment={item.fragment_id}
      onClick={() =>
        open({ source: item.source_id, fragment: item.fragment_id })
      }
    >
      <span>
        <BookOpenText size={16} /> {n && "[" + n + "] "}
        {locator(item.locator)} {item.trusted ? " · Доверенный автор" : ""}
        {item.current === false ? " · Архив" : ""}
        {item.name && " · " + item.name}
      </span>
      <small>{item.quote}</small>
    </button>
  );
}
export function Dialog({
  title,
  children,
  close,
  drawer = false,
  busy = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  drawer?: boolean;
  busy?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={drawer ? "drawer" : ""}
      aria-label={title}
      onCancel={(e) => {
        if (busy) e.preventDefault();
        else close();
      }}
      onClick={(e) => {
        if (!busy && e.target === ref.current) close();
      }}
    >
      <div className="dialogBody">
        <header className="between">
          <h2>{title}</h2>
          <button
            className="icon"
            aria-label="Закрыть"
            disabled={busy}
            onClick={close}
          >
            <X size={20} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <BookOpenText size={27} />
      <div>{children}</div>
    </div>
  );
}
