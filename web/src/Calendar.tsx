import { useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { date, Dialog, useApp, useLoad, type Task } from "./core";
import "./calendar.css";

type Deadline = Task & { course_id: number; course_name: string };

const weekdays = [
  ["Пн", "Понедельник"],
  ["Вт", "Вторник"],
  ["Ср", "Среда"],
  ["Чт", "Четверг"],
  ["Пт", "Пятница"],
  ["Сб", "Суббота"],
  ["Вс", "Воскресенье"],
];
// Дата без времени остаётся календарным днём независимо от часового пояса устройства.
function monthDate(key: string) {
  return new Date(key + "-01T00:00:00Z");
}

function monthName(key: string) {
  const name = monthDate(key).toLocaleDateString("ru-RU", {
    month: "long",
    timeZone: "UTC",
  });
  return name[0].toUpperCase() + name.slice(1) + " " + key.slice(0, 4);
}

function shift(key: string, offset: number) {
  const start = monthDate(key);
  start.setUTCMonth(start.getUTCMonth() + offset);
  return start.toISOString().slice(0, 7);
}

function Month({
  month,
  days,
  today,
  all,
  select,
}: {
  month: string;
  days: Map<string, Deadline[]>;
  today: string;
  all: boolean;
  select: (day: string) => void;
}) {
  const start = monthDate(month);
  const lead = (start.getUTCDay() + 6) % 7;
  start.setUTCMonth(start.getUTCMonth() + 1, 0);
  const count = start.getUTCDate();
  const weeks = Math.ceil((lead + count) / 7);
  return (
    <table className="cal-grid" aria-label={monthName(month)}>
      <thead>
        <tr>
          {weekdays.map(([short, full]) => (
            <th scope="col" key={short} aria-label={full}>
              {short}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {Array.from({ length: weeks }, (_, week) => (
          <tr key={week}>
            {weekdays.map(([short], column) => {
              const number = week * 7 + column + 1 - lead;
              if (number < 1 || number > count)
                return <td className="cal-blank" key={short} />;
              const day = month + "-" + String(number).padStart(2, "0");
              const due = days.get(day) ?? [];
              const dayLabel = (
                <time
                  dateTime={day}
                  aria-current={day === today ? "date" : undefined}
                >
                  {number}
                </time>
              );
              if (!due.length)
                return (
                  <td key={short}>
                    <div className="cal-day">{dayLabel}</div>
                  </td>
                );
              const summary = due
                .map((t) =>
                  [all && t.course_name, t.title, t.deadline?.slice(11, 16)]
                    .filter(Boolean)
                    .join(" · "),
                )
                .join(", ");
              return (
                <td key={short}>
                  <button
                    className="cal-day cal-due"
                    data-date={day}
                    aria-label={date(day, true) + " · " + summary}
                    title={summary}
                    onClick={() => select(day)}
                  >
                    {dayLabel}
                    <span className="cal-count">{due.length}</span>
                    {due.slice(0, 2).map((t) => (
                      <span
                        key={t.id}
                        className="cal-event"
                        data-tone={all ? t.course_id % 4 : undefined}
                      >
                        <span>{t.title}</span>
                        {t.deadline?.includes("T") && (
                          <span>{t.deadline.slice(11, 16)}</span>
                        )}
                        {all && (
                          <span className="cal-course">{t.course_name}</span>
                        )}
                      </span>
                    ))}
                    {due.length > 2 && (
                      <span className="cal-more">Ещё {due.length - 2}</span>
                    )}
                  </button>
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function DeadlineCalendar({ onReview }: { onReview?: () => void }) {
  const { course, courses, tasks, revision, go } = useApp();
  const [all, setAll] = useState(false);
  const [chosen, setChosen] = useState<string>();
  const [semester, setSemester] = useState(false);
  const [opened, setOpened] = useState("");
  const others = useLoad<Deadline[]>(all ? "/calendar" : "", revision);
  const today = new Date().toLocaleDateString("sv-SE", {
    timeZone: course.timezone,
  });
  const entries = all
    ? (others ?? [])
    : tasks.map((t) => ({
        ...t,
        course_id: course.id,
        course_name: course.name,
      }));
  const days = new Map<string, Deadline[]>();
  const undated = entries.filter((t) => !t.deadline);
  for (const entry of entries
    .filter((t) => t.deadline)
    .sort((a, b) => a.deadline!.localeCompare(b.deadline!))) {
    const day = entry.deadline!.slice(0, 10);
    if (!days.has(day)) days.set(day, []);
    days.get(day)!.push(entry);
  }
  const dates = [...days.keys()];
  const nearest = dates.find((day) => day >= today) ?? dates.at(-1) ?? today;
  const month = chosen ?? nearest.slice(0, 7);
  const months = [...new Set(dates.map((day) => day.slice(0, 7)))];
  const options = [...new Set([...months, today.slice(0, 7), month])].sort();
  const visibleMonths = semester && months.length ? months : [month];
  const openedTasks = days.get(opened);
  const needsReview = tasks.some((t) =>
    t.claims.some((c) => c.attribute === "deadline" && c.state === "pending"),
  );
  function visit(task: Deadline) {
    // Положительные значения в адресе заняты фильтрами заданий.
    if (task.course_id === course.id) go("Задания", -task.id);
    else location.hash = [task.course_id, "Задания", -task.id].join("/");
  }
  function scope(value: boolean) {
    setAll(value);
    setChosen(undefined);
  }
  function jump(key?: string) {
    setChosen(key);
    setSemester(false);
  }
  function select(day: string) {
    const events = days.get(day)!;
    if (events.length === 1) visit(events[0]);
    else setOpened(day);
  }
  return (
    <>
      <section className="box deadline-calendar" aria-label="Календарь сроков">
        <div className="between">
          <h2>
            <CalendarDays size={20} aria-hidden /> Календарь сроков
          </h2>
          {courses.length > 1 && (
            <div className="cal-mode" role="group" aria-label="Предметы">
              <button aria-pressed={!all} onClick={() => scope(false)}>
                Этот курс
              </button>
              <button aria-pressed={all} onClick={() => scope(true)}>
                Все предметы
              </button>
            </div>
          )}
        </div>
        <div className="between cal-controls">
          {!semester && (
            <div className="cal-month-nav">
              <button
                className="icon"
                aria-label="Предыдущий месяц"
                disabled={month === "0001-01"}
                onClick={() => jump(shift(month, -1))}
              >
                <ChevronLeft size={18} />
              </button>
              <select
                aria-label="Месяц"
                value={month}
                onChange={(e) => jump(e.target.value)}
              >
                {options.map((m) => (
                  <option key={m} value={m}>
                    {monthName(m)}
                  </option>
                ))}
              </select>
              <button
                className="icon"
                aria-label="Следующий месяц"
                disabled={month === "9999-12"}
                onClick={() => jump(shift(month, 1))}
              >
                <ChevronRight size={18} />
              </button>
              <button className="thin" onClick={() => jump(today.slice(0, 7))}>
                Сегодня
              </button>
            </div>
          )}
          {semester && <h3>{all ? "Все сроки" : course.semester}</h3>}
          <div className="row">
            <button className="link" onClick={() => jump()}>
              Ближайшие сроки
            </button>
            <button
              className="thin"
              aria-pressed={semester}
              onClick={() => setSemester(!semester)}
            >
              {semester ? "Один месяц" : "Весь семестр"}
            </button>
          </div>
        </div>
        {all && !others ? (
          <p role="status">Загружаем сроки…</p>
        ) : (
          <>
            <div
              className={
                dates.length ? "between cal-note" : "between cal-note cal-empty"
              }
            >
              <small aria-live="polite">
                {!dates.length
                  ? "Здесь появятся подтверждённые сроки."
                  : !semester && !months.includes(month)
                    ? "В этом месяце нет подтверждённых сроков."
                    : "Выберите отмеченный день, чтобы открыть задание."}
                {all && dates.length > 0
                  ? " Время указано в часовом поясе каждого курса."
                  : ""}
              </small>
              {needsReview && (
                <button
                  className="link"
                  onClick={onReview ?? (() => go("Задания", 1))}
                >
                  {all ? "Проверить даты этого курса" : "Проверить даты"}{" "}
                  <ChevronRight size={15} />
                </button>
              )}
            </div>
            <div className={semester ? "cal-semester" : ""}>
              {visibleMonths.map((m) => (
                <div key={m} className="cal-month">
                  {semester && (
                    <button className="link" onClick={() => jump(m)}>
                      {monthName(m)}
                      <ChevronRight size={16} />
                    </button>
                  )}
                  <Month
                    month={m}
                    days={days}
                    today={today}
                    all={all}
                    select={select}
                  />
                </div>
              ))}
            </div>
          </>
        )}
      </section>
      {undated.length > 0 && (
        <section className="box">
          <h2>Пока без даты</h2>
          <div className="row">
            {undated.map((t) => (
              <button key={t.id} onClick={() => visit(t)}>
                {t.title}
              </button>
            ))}
          </div>
        </section>
      )}
      {openedTasks && (
        <Dialog title={date(opened, true)} close={() => setOpened("")}>
          {openedTasks.map((t) => (
            <button className="cal-choice" key={t.id} onClick={() => visit(t)}>
              <span>
                {t.title}
                <small>{t.course_name}</small>
              </span>
              {t.deadline?.slice(11, 16)}
              <ChevronRight size={18} />
            </button>
          ))}
        </Dialog>
      )}
    </>
  );
}
