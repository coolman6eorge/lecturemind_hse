import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  CalendarDays,
  GraduationCap,
  ChevronRight,
  CirclePlus,
  FolderOpen,
  Inbox,
  LayoutDashboard,
  LogOut,
  MessagesSquare,
  Plus,
  Archive,
  ArchiveRestore,
  X,
} from "lucide-react";
import {
  api,
  Context,
  Dialog,
  message,
  useApp,
  type Course,
  type Lesson,
  type Page,
  type Panel,
  type Source,
  type Task,
  type User,
} from "./core";
import { Lessons, Materials, Reader } from "./Library";
import { InboxPage } from "./Imports";
import { Examples } from "./Examples";
import { ServerMode } from "./Processing";
import { Tasks, DeadlineCalendar, pending, conflict } from "./Tasks";
import { Questions } from "./Questions";

const pages = {
  Обзор: LayoutDashboard,
  Занятия: BookOpen,
  Материалы: FolderOpen,
  Задания: CalendarDays,
  Вопросы: MessagesSquare,
  Входящие: Inbox,
};
function Logo() {
  return (
    <div className="brand">
      <img width="35" height="35" src="/mark.svg" alt="" />
      LectureMind
    </div>
  );
}
function Illustration() {
  return (
    <svg
      aria-hidden="true"
      className="illustration"
      viewBox="0 0 360 236"
      fill="none"
    >
      <ellipse
        cx="176"
        cy="210"
        rx="131"
        ry="15"
        fill="#103937"
        opacity=".34"
      />
      <g transform="rotate(-13 180 120)">
        <rect x="77" y="46" width="172" height="150" rx="10" fill="#7fbda2" />
        <path
          d="M92 75h127M92 91h72M92 107h116M92 123h108M92 139h53"
          stroke="#326557"
          strokeWidth="5"
          strokeLinecap="round"
        />
      </g>
      <g transform="rotate(8 188 130)">
        <rect x="116" y="28" width="166" height="176" rx="11" fill="#e1cf9e" />
        <rect x="115" y="23" width="166" height="176" rx="11" fill="#fffbed" />
        <path
          d="M135 49h47"
          stroke="#18564c"
          strokeWidth="9"
          strokeLinecap="round"
        />
        <path
          d="M134 77h124M134 92h75M134 107h109M134 122h92M134 137h117M134 152h83"
          stroke="#a3b8aa"
          strokeWidth="5"
          strokeLinecap="round"
        />
        <path d="M135 89h76" stroke="#f8c575" strokeWidth="10" opacity=".8" />
        <path d="M221 23v50l15-12 15 12V23" fill="#eaa351" />
      </g>
      <rect x="36" y="130" width="159" height="52" rx="14" fill="#d6f1dc" />
      <circle cx="65" cy="156" r="15" fill="#14675c" />
      <path d="M61 149l11 7-11 7z" fill="#fff" />
      {[6, 14, 9, 20, 30, 17, 11, 20, 13, 26, 10, 17, 7, 10].map((h, i) => (
        <rect
          key={i}
          x={92 + i * 6.2}
          y={156 - h / 2}
          width="3"
          height={h}
          rx={2}
          fill="#14675c"
        />
      ))}
      <circle cx="278" cy="172" r="27" fill="#ffcc7c" />
      <path
        d="M266 172l8 8 15-17"
        stroke="#184943"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="5"
      />
      <path
        d="M60 66l-8-11m25 2-1-17M50 82l-18-4M312 130l16-7m-20-12 10-13"
        stroke="#edc97c"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}
function Login({ enter }: { enter: (u: User) => void }) {
  const [demo, setDemo] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api<{ demo: boolean }>("/health/live")
      .then((r) => setDemo(r.demo))
      .catch((e) => setError(message(e)));
  }, []);
  async function login(form: HTMLFormElement) {
    setBusy(true);
    setError("");
    try {
      await api("/sessions", "POST", Object.fromEntries(new FormData(form)));
      localStorage.setItem("lm-session", "yes");
      enter(await api<User>("/me"));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="welcome">
      <div className="entry">
        <div className="pitch">
          <Logo />
          <Illustration />
          <h1>
            Весь семестр
            <br />
            под рукой
          </h1>
          <p>
            Загрузите записи лекций и переписку. Находите сроки и проверяйте
            ответы по первоисточникам.
          </p>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void login(e.currentTarget);
          }}
        >
          <h1>Вход в кабинет</h1>
          <p>Откройте свои курсы и материалы</p>
          <label>
            Логин
            <input name="login" autoComplete="username" required />
          </label>
          <label>
            Пароль
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <button className="primary" disabled={busy}>
            Войти <ArrowRight size={18} />
          </button>
          {demo && <small>Учебный стенд · student / student-demo</small>}
          {demo && (
            <small>Загружайте только учебные примеры без личных данных.</small>
          )}
        </form>
      </div>
    </div>
  );
}
function Overview() {
  const { course, tasks, lessons, sources, go } = useApp();
  return (
    <>
      <section className="hero">
        <div>
          <div className="eyebrow">{course.semester}</div>
          <h1>{course.name}</h1>
          <p>
            {sources.length
              ? `Материалов — ${sources.length}  ·  Занятий — ${lessons.length}`
              : "Добавьте лекции или переписку, чтобы найти задания и сроки."}
          </p>
          <div className="row">
            <button onClick={() => go("Занятия")}>
              <Plus size={17} />
              Добавить материалы
            </button>
            {sources.length > 0 && (
              <button className="ghost" onClick={() => go("Вопросы")}>
                Задать вопрос <ArrowRight size={16} />
              </button>
            )}
          </div>
        </div>
        <Illustration />
      </section>
      <div className="metrics">
        {(["На проверке", "Расхождения", "Без даты"] as const).map(
          (text, i) => (
            <button key={i} onClick={() => go("Задания", i + 1)}>
              <b>
                {
                  tasks.filter([pending, conflict, (t: Task) => !t.deadline][i])
                    .length
                }
              </b>
              <span>{text}</span>
              <ChevronRight size={18} />
            </button>
          ),
        )}
      </div>
      <DeadlineCalendar />
    </>
  );
}
function route() {
  const [cid, encoded, id] = location.hash.slice(1).split("/");
  const page =
    Object.keys(pages).find((key) => encodeURIComponent(key) === encoded) ||
    "Обзор";
  return {
    cid: Number(cid) || 0,
    page: (Object.hasOwn(pages, page) ? page : "Обзор") as Page,
    id: Number(id) || 0,
  };
}
type Data = {
  course: Course;
  lessons: Lesson[];
  sources: Source[];
  tasks: Task[];
};
async function all<T>(url: string) {
  let list: T[] = [];
  const prefix = url + (url.includes("?") ? "&" : "?");
  for (;;) {
    const page = await api<T[]>(prefix + "limit=500&offset=" + list.length);
    list = list.concat(page);
    if (page.length < 500) return list;
  }
}
function Workspace({ user, logout }: { user: User; logout: () => void }) {
  const [courses, setCourses] = useState<Course[]>([]),
    [data, setData] = useState<Data>(),
    [examples, showExamples] = useState(false),
    [newCourse, create] = useState(false),
    [archive, showArchive] = useState<Course | "list">(),
    [archived, setArchived] = useState<Course[]>(),
    [saving, setSaving] = useState<number>();
  const [panel, open] = useState<Panel | null>(null),
    [selected, select] = useState<number[]>([]);
  const [revision, tick] = useState(0),
    [notice, notify] = useState(""),
    [where, navigate] = useState(route);
  const error = useCallback((e: unknown) => notify(message(e)), []);
  const refresh = useCallback(() => tick((r) => r + 1), []);
  function run(fn: () => Promise<void>) {
    notify("");
    void fn().catch(error);
  }
  function visit(cid: number, page: Page = "Обзор", id = 0) {
    location.hash = [cid, page, id].join("/");
  }
  const current = courses.find((c) => c.id === where.cid) ?? courses.at(-1);
  const cid = current?.id ?? 0;
  const go = (page: Page, id = 0) => visit(cid, page, id);
  useEffect(() => {
    function change() {
      navigate(route());
      open(null);
      notify("");
      window.scrollTo(0, 0);
    }
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    void all<Course>("/courses").then(setCourses).catch(error);
  }, [error]);
  useEffect(() => {
    if (archive !== "list") return;
    let alive = true;
    all<Course>("/courses?archived=true")
      .then((list) => {
        if (alive) setArchived(list);
      })
      .catch((e) => {
        if (alive) error(e);
      });
    return () => {
      alive = false;
    };
  }, [archive, error]);
  useEffect(() => {
    select([]);
    open(null);
  }, [cid]);
  useEffect(() => {
    let alive = true;
    if (cid && !saving) {
      const path = "/courses/" + cid;
      Promise.all([
        api<Course>(path),
        all<Lesson>(path + "/lessons"),
        all<Source>(path + "/sources"),
        api<Task[]>(path + "/assignments"),
      ])
        .then(([course, lessons, sources, tasks]) => {
          if (alive) setData({ course, lessons, sources, tasks });
        })
        .catch((e) => {
          if (alive) error(e);
        });
    }
    return () => {
      alive = false;
    };
  }, [cid, revision, error, saving]);
  const processing = data?.sources.some((s) =>
    ["queued", "running", "retry_wait"].includes(s.state),
  );
  useEffect(() => {
    if (!processing || saving) return;
    const id = setInterval(refresh, 2600);
    return () => clearInterval(id);
  }, [processing, refresh, saving]);
  function add(form: HTMLFormElement) {
    run(async () => {
      const c = await api<Course>(
        "/courses",
        "POST",
        Object.fromEntries(new FormData(form)),
      );
      setCourses([...courses, c]);
      visit(c.id);
      create(false);
    });
  }
  function closeArchive() {
    showArchive(undefined);
    setArchived(undefined);
    notify("");
  }
  async function setCourseArchived(course: Course, hidden: boolean) {
    if (saving) return;
    setSaving(course.id);
    notify("");
    try {
      const updated = await api<Course>(
        "/courses/" + course.id + "/archive",
        "PUT",
        {
          archived: hidden,
        },
      );
      const active = courses.filter((c) => c.id !== course.id);
      if (!hidden) active.push(updated);
      const next = active.at(-1);
      setCourses(active);
      setData(undefined);
      select([]);
      open(null);
      closeArchive();
      history.replaceState(
        null,
        "",
        next ? "#" + next.id + "/Обзор/0" : location.pathname + location.search,
      );
      navigate(route());
      window.scrollTo(0, 0);
    } catch (e) {
      error(e);
    } finally {
      setSaving(undefined);
    }
  }
  const noticeBox = notice && (
    <div role="alert" className="warn">
      <AlertCircle size={18} />
      {notice}
      <button
        className="icon"
        aria-label="Скрыть ошибку"
        onClick={() => notify("")}
      >
        <X size={16} />
      </button>
    </div>
  );
  return (
    <div className="shell">
      <aside>
        <Logo />
        <div className="courseSelector">
          <select
            aria-label="Текущий курс"
            onChange={(e) => visit(+e.target.value)}
            value={cid || 0}
          >
            {!courses.length && <option value={0}>Мои курсы</option>}
            {courses.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} · {c.semester}
              </option>
            ))}
          </select>
          <button
            className="icon"
            title="Новый курс"
            aria-label="Новый курс"
            onClick={() => create(true)}
          >
            <CirclePlus size={20} />
          </button>
          {current && (
            <button
              className="icon"
              aria-haspopup="dialog"
              title="Убрать курс в архив"
              aria-label="Убрать курс в архив"
              onClick={() => {
                notify("");
                showArchive(current);
              }}
            >
              <Archive size={18} />
            </button>
          )}
        </div>
        <nav>
          {Object.entries(pages).map(([name, Icon]) => (
            <button
              aria-current={where.page === name ? "page" : undefined}
              key={name}
              onClick={() => go(name as Page)}
              disabled={!cid}
            >
              <Icon size={19} />
              {name}
            </button>
          ))}
        </nav>
        <div className="courseTools">
          <button
            className="exampleLink"
            aria-haspopup="dialog"
            onClick={() => {
              notify("");
              showArchive("list");
            }}
          >
            <ArchiveRestore size={18} />
            Архив курсов
          </button>
          {user.demo && (
            <button className="exampleLink" onClick={() => showExamples(true)}>
              <GraduationCap size={19} />
              Примеры предметов
            </button>
          )}
        </div>
        <div className="account">
          <span className="avatar">{user.login[0].toUpperCase()}</span>
          <div>
            <b>{user.login}</b>
            <small>{user.demo ? "Учебный стенд" : "Личный кабинет"}</small>
          </div>
          <button
            title="Выйти"
            aria-label="Выйти"
            className="icon"
            onClick={() =>
              run(async () => {
                await api("/sessions/current", "DELETE");
                logout();
              })
            }
          >
            <LogOut size={18} />
          </button>
        </div>
      </aside>
      <main>
        <div className="between heading">
          <h1>{where.page}</h1>
          <ServerMode user={user} />
        </div>
        {!newCourse && !archive && !panel && noticeBox}
        {!cid ? (
          <div className="hero">
            <div>
              <h1>Нет активных курсов</h1>
              <p>Создайте новый курс или верните один из архива.</p>
              <div className="row">
                <button onClick={() => create(true)}>
                  <Plus size={18} />
                  Создать курс
                </button>
                {user.demo && (
                  <button className="ghost" onClick={() => showExamples(true)}>
                    Выбрать пример
                  </button>
                )}
              </div>
            </div>
            <Illustration />
          </div>
        ) : data?.course.id !== cid ? (
          <p role="status">Загружаем курс…</p>
        ) : (
          <Context.Provider
            key={cid}
            value={{
              user,
              ...data,
              courses,
              selected,
              select,
              open,
              go,
              refresh,
              error,
              run,
              revision,
            }}
          >
            {processing && where.page === "Задания" && (
              <div role="status" className="between">
                <p>Обрабатываем материалы. Найденные задания появятся здесь.</p>
                <button className="link" onClick={() => go("Материалы")}>
                  Ход обработки
                </button>
              </div>
            )}
            {where.page === "Обзор" ? (
              <Overview />
            ) : where.page === "Занятия" ? (
              <Lessons id={where.id} />
            ) : where.page === "Материалы" ? (
              <Materials />
            ) : where.page === "Входящие" ? (
              <InboxPage />
            ) : where.page === "Задания" ? (
              <Tasks key={where.id} initial={where.id} />
            ) : (
              <Questions />
            )}
            {panel && (
              <Reader key={panel.source} panel={panel}>
                {noticeBox}
              </Reader>
            )}
          </Context.Provider>
        )}
      </main>
      {examples && (
        <Examples
          user={user}
          close={() => showExamples(false)}
          onOpen={async (id) => {
            setCourses(await all<Course>("/courses"));
            refresh();
            showExamples(false);
            visit(id, "Задания");
          }}
        />
      )}
      {newCourse && (
        <Dialog close={() => create(false)} title="Новый курс">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              add(e.currentTarget);
            }}
          >
            <label>
              Название курса
              <input
                name="name"
                required
                maxLength={100}
                placeholder="Например, Алгоритмы"
              />
            </label>
            <label>
              Семестр
              <input
                name="semester"
                defaultValue="Зима 2026/27"
                maxLength={80}
                required
              />
            </label>
            <label>
              Часовой пояс
              <input required name="timezone" defaultValue="Europe/Moscow" />
            </label>
            {noticeBox}
            <button className="primary">Создать курс</button>
          </form>
        </Dialog>
      )}
      {archive === "list" ? (
        <Dialog title="Архив курсов" busy={!!saving} close={closeArchive}>
          {archived ? noticeBox : notice && <p role="alert">{notice}</p>}
          {!archived && !notice && <p role="status">Загружаем архив…</p>}
          {archived?.length === 0 && <p>В архиве пока нет курсов.</p>}
          {archived?.map((course) => (
            <div className="between archivedCourse" key={course.id}>
              <div>
                <strong>{course.name}</strong>
                <small>{course.semester}</small>
              </div>
              <button
                className="thin"
                aria-label={`Вернуть курс «${course.name}» · ${course.semester}`}
                disabled={!!saving}
                onClick={() => void setCourseArchived(course, false)}
              >
                <ArchiveRestore size={16} />
                {saving === course.id ? "Возвращаем…" : "Вернуть"}
              </button>
            </div>
          ))}
        </Dialog>
      ) : (
        archive && (
          <Dialog
            title="Убрать курс в архив?"
            busy={!!saving}
            close={closeArchive}
          >
            <strong>
              {archive.name} · {archive.semester}
            </strong>
            <p>
              Файлы, задания и история сохранятся. Обработка записей
              продолжится. Курс можно вернуть из раздела «Архив курсов».
            </p>
            {noticeBox}
            <div className="row courseActions">
              <button disabled={!!saving} onClick={closeArchive}>
                Отмена
              </button>
              <button
                className="primary"
                disabled={!!saving}
                onClick={() => void setCourseArchived(archive, true)}
              >
                <Archive size={17} />
                {saving ? "Архивируем…" : "В архив"}
              </button>
            </div>
          </Dialog>
        )
      )}
    </div>
  );
}
export default function App() {
  const [user, set] = useState<User>(),
    [checking, wait] = useState(!!localStorage.getItem("lm-session"));
  const logout = useCallback(() => {
    localStorage.removeItem("lm-session");
    location.hash = "";
    set(undefined);
  }, []);
  useEffect(() => {
    window.addEventListener("session-ended", logout);
    if (checking)
      api<User>("/me")
        .then(set)
        .catch(logout)
        .finally(() => wait(false));
    return () => window.removeEventListener("session-ended", logout);
  }, [checking, logout]);
  if (checking) return <p role="status">Загружаем кабинет…</p>;
  return user ? (
    <Workspace user={user} logout={logout} />
  ) : (
    <Login enter={set} />
  );
}
