import { useState } from "react";
import { DeadlineCalendar } from "./Calendar";
import { CalendarDays, History, RefreshCw } from "lucide-react";
import {
  api,
  Badge,
  Cite,
  date,
  Empty,
  label,
  useApp,
  useLoad,
  type Task,
  type Claim,
} from "./core";
export { DeadlineCalendar };
type Log = {
  id: number;
  action: string;
  reason: string;
  created: string;
  details: { old: string; value: string; attribute: string };
};
export function pending(t: Task) {
  return t.claims.some((c) => c.state === "pending");
}
export function conflict(t: Task) {
  return (
    t.claims.filter(
      (c) =>
        c.attribute === "deadline" &&
        c.value &&
        ["pending", "confirmed"].includes(c.state),
    ).length > 1
  );
}
const tracker = {
  open: "Не начато",
  in_progress: "В работе",
  submitted: "Сдано",
  revision: "На доработке",
  accepted: "Принято",
};
function ClaimRow({ t, c }: { t: Task; c: Claim }) {
  const { run, refresh } = useApp();
  const [fix, setFix] = useState(false);
  const due = c.attribute === "deadline",
    change = due && t.deadline && c.value;
  function decide(action: string, value?: string, reason?: string) {
    run(async () => {
      await api("/claims/" + c.id + "/decisions", "POST", {
        action,
        value,
        reason,
        version: t.version,
      });
      setFix(false);
      refresh();
    });
  }
  return (
    <div className="fact">
      <div className="between">
        <b>
          {label(c.attribute)} · {due ? date(c.value, true) : c.value}
        </b>
        <Badge state={c.state} />
      </div>
      {change && c.state === "pending" && (
        <div className="warning">
          Сейчас действует {date(t.deadline, true)}. Предлагается{" "}
          {date(c.value, true)}.
        </div>
      )}
      <small>{c.reason}</small>
      {c.evidence.slice(0, 1).map((e) => (
        <Cite key={e.fragment_id} item={e} />
      ))}
      {c.evidence.length > 1 && (
        <details>
          <summary>Другие источники · {c.evidence.length - 1}</summary>
          {c.evidence.slice(1).map((e) => (
            <Cite key={e.fragment_id} item={e} />
          ))}
        </details>
      )}
      {c.state === "pending" && (
        <div className="row">
          {c.value && (
            <button className="primary" onClick={() => decide("confirm")}>
              {change ? "Принять изменение" : "Подтвердить"}
            </button>
          )}
          <button onClick={() => setFix(!fix)}>Исправить</button>
          <button className="link danger" onClick={() => decide("reject")}>
            Отклонить
          </button>
        </div>
      )}
      {fix && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            decide(
              "correct",
              String(f.get("value")) +
                (f.get("clock") ? "T" + f.get("clock") : ""),
              String(f.get("reason")),
            );
          }}
        >
          <div className="fields">
            <label>
              Новое значение
              <input
                type={due ? "date" : "text"}
                required
                name="value"
                defaultValue={due ? c.value?.slice(0, 10) : c.value || ""}
              />
            </label>
            {due && (
              <label>
                Время, если известно
                <input
                  type="time"
                  name="clock"
                  defaultValue={c.value?.slice(11)}
                />
              </label>
            )}
          </div>
          <label>
            Обоснование
            <input name="reason" maxLength={500} required />
          </label>
          <button className="primary">Сохранить исправление</button>
        </form>
      )}
    </div>
  );
}
function Card({ t }: { t: Task }) {
  const { run, revision, refresh, course } = useApp();
  const [show, set] = useState(false);
  const history = useLoad<Log[]>(
    show ? "/assignments/" + t.id + "/history" : "",
    revision,
  );
  return (
    <section className="box" data-task={t.title}>
      <div className="between">
        <h2>{t.title}</h2>
        <div className="row">
          <small>Моя отметка</small>
          <select
            aria-label={"Статус · " + t.title}
            value={t.progress}
            onChange={(e) =>
              run(async () => {
                await api("/assignments/" + t.id, "PATCH", {
                  progress: e.target.value,
                });
                refresh();
              })
            }
          >
            {Object.entries(tracker).map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="row">
        <CalendarDays size={17} />
        {date(t.deadline, true)} {conflict(t) && <Badge state="conflict" />}
      </div>
      {t.claims.map((c) => (
        <ClaimRow key={c.id} c={c} t={t} />
      ))}
      <button className="link" onClick={() => set(!show)}>
        <History size={16} />
        История решений
      </button>
      {show &&
        (history?.length ? (
          history.map((h) => (
            <div key={h.id} className="line">
              <small>
                {new Date(h.created).toLocaleString("ru-RU", {
                  timeZone: course.timezone,
                })}{" "}
                · {label(h.action)}
              </small>
              {h.details.old && h.details.old + " → "}
              {h.details.value} {h.reason}
            </div>
          ))
        ) : (
          <p>Пока нет решений</p>
        ))}
    </section>
  );
}
export function Tasks({ initial }: { initial: number }) {
  const { tasks, refresh, go } = useApp();
  const [mode, set] = useState(initial);
  if (initial < 0) {
    const task = tasks.find((t) => t.id === -initial);
    return (
      <>
        <div className="row">
          <button onClick={() => go("Задания", 4)}>
            <CalendarDays size={16} />К календарю
          </button>
          <button className="link" onClick={() => go("Задания")}>
            Все задания
          </button>
        </div>
        {task ? <Card t={task} /> : <Empty>Задание недоступно</Empty>}
      </>
    );
  }
  const filtered = tasks.filter(
    [() => true, pending, conflict, (t: Task) => !t.deadline][mode] ||
      (() => true),
  );
  return (
    <>
      <div className="between">
        <div className="row">
          {["Все", "На проверке", "Расхождения", "Без даты", "Календарь"].map(
            (name, i) => (
              <button key={i} aria-pressed={i === mode} onClick={() => set(i)}>
                {name}
              </button>
            ),
          )}
        </div>
        <button className="link" onClick={refresh}>
          <RefreshCw size={15} />
          Обновить
        </button>
      </div>
      {mode === 4 ? (
        <DeadlineCalendar onReview={() => set(1)} />
      ) : filtered.length ? (
        filtered
          .sort((a, b) => (a.deadline || "Я").localeCompare(b.deadline || "Я"))
          .map((t) => <Card t={t} key={t.id} />)
      ) : (
        <Empty>Заданий в этой выборке нет</Empty>
      )}
    </>
  );
}
