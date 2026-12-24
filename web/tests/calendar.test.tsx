import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { Context, type Scope, type Task } from "../src/core";
import { DeadlineCalendar, Tasks } from "../src/Tasks";

const course = {
  id: 1,
  name: "Сети",
  semester: "Весна 2028",
  timezone: "Europe/Moscow",
};
function assignment(id: number, deadline: string | null): Task {
  return {
    id,
    deadline,
    title: "Задание " + id,
    claims: [],
    version: 1,
    progress: "open",
  };
}
const proposal = {
  id: 1,
  attribute: "deadline",
  value: "2028-03-15",
  state: "pending",
  precision: "date",
  reason: "Предложение",
  evidence: [],
};
function context(tasks: Task[]): Scope {
  return {
    user: {
      login: "студент",
      id: 1,
      demo: true,
      ai: false,
      llm_provider: "off",
      llm_model: null,
      asr_provider: "off",
      embedding_provider: "off",
    },
    course,
    courses: [course],
    tasks,
    revision: 1,
    lessons: [],
    sources: [],
    selected: [],
    select: vi.fn(),
    go: vi.fn(),
    open: vi.fn(),
    refresh: vi.fn(),
    error: vi.fn(),
    run: vi.fn(),
  };
}
const panel = (scope: Scope, initial?: number) => (
  <Context.Provider value={scope}>
    {initial == null ? <DeadlineCalendar /> : <Tasks initial={initial} />}
  </Context.Provider>
);
const click = (name: string | RegExp) =>
  fireEvent.click(screen.getByRole("button", { name }));
const month = (name: string) => screen.getByRole("table", { name });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  // В Москве уже наступило 29 февраля.
  vi.setSystemTime(new Date("2028-02-28T22:30:00Z"));
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

it("строит календарь в часовом поясе курса и не выдаёт предложение за срок", () => {
  const task = assignment(1, null);
  task.claims.push(proposal);
  const scope = context([task]);
  render(panel(scope));
  const table = month("Февраль 2028");
  const headings = within(table).getAllByRole("columnheader");
  expect(headings.map((h) => h.textContent)).toEqual([
    "Пн",
    "Вт",
    "Ср",
    "Чт",
    "Пт",
    "Сб",
    "Вс",
  ]);
  expect(table.querySelectorAll("time")).toHaveLength(29);
  expect(table.querySelector("[aria-current=date]")?.textContent).toBe("29");
  expect(
    table.querySelector("tbody tr:last-child td:nth-child(2)")?.textContent,
  ).toBe("29");
  expect(within(table).queryByRole("button")).toBeNull();
  expect(screen.queryByText("Все предметы")).toBeNull();
  expect(screen.getByText("Пока без даты")).toBeTruthy();
  click("Проверить даты");
  expect(scope.go).toHaveBeenCalledWith("Задания", 1);
  click("Задание 1");
  expect(scope.go).toHaveBeenCalledWith("Задания", -1);
});

it("возвращает к проверке срока из календаря даже при адресе открытого фильтра", () => {
  const task = assignment(1, null);
  task.claims.push(proposal);
  const scope = context([task]);
  render(panel(scope, 1));
  click("Календарь");
  click("Проверить даты");
  expect(screen.getByText("Подтвердить")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
});

it("открывает последний срок прошедшего семестра, меняет год и показывает месяцы с дедлайнами", () => {
  const scope = context([
    assignment(1, "2026-10-31"),
    assignment(2, "2026-12-01"),
  ]);
  render(panel(scope));
  expect(month("Декабрь 2026").textContent).not.toContain("00:00");
  click("Следующий месяц");
  expect(month("Январь 2027")).toBeTruthy();
  expect(
    screen.getByText("В этом месяце нет подтверждённых сроков."),
  ).toBeTruthy();
  click("Предыдущий месяц");
  expect(month("Декабрь 2026")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Месяц"), {
    target: { value: "2026-10" },
  });
  expect(month("Октябрь 2026")).toBeTruthy();
  click("Сегодня");
  expect(month("Февраль 2028")).toBeTruthy();
  click("Ближайшие сроки");
  expect(month("Декабрь 2026")).toBeTruthy();
  click("Весь семестр");
  expect(screen.getAllByRole("table")).toHaveLength(2);
  click("Октябрь 2026");
  expect(screen.getAllByRole("table")).toHaveLength(1);
  click(/31 октября .*Задание 1/);
  expect(scope.go).toHaveBeenCalledWith("Задания", -1);
});

it("перемещает задание после подтверждения переноса и выбирает ближайшее из будущих", () => {
  const scope = context([
    assignment(1, "2028-02-27"),
    assignment(2, "2028-03-12"),
  ]);
  const view = render(panel(scope));
  expect(month("Март 2028")).toBeTruthy();
  view.rerender(
    panel({
      ...scope,
      tasks: [assignment(1, "2028-02-27"), assignment(2, "2028-04-04")],
    }),
  );
  expect(month("Апрель 2028")).toBeTruthy();
  click("Весь семестр");
  expect(screen.queryByRole("table", { name: "Март 2028" })).toBeNull();
  click("Один месяц");
  expect(screen.getAllByRole("table")).toHaveLength(1);
});

it("даёт выбрать одно из нескольких заданий в день и не подставляет время к дате", () => {
  const scope = context([
    assignment(1, "2028-03-15T17:30"),
    assignment(2, "2028-03-15"),
    assignment(3, "2028-03-15T09:00"),
  ]);
  render(panel(scope));
  expect(screen.getByText("Ещё 1")).toBeTruthy();
  click(/15 марта/);
  click("Закрыть");
  expect(screen.queryByRole("dialog")).toBeNull();
  click(/15 марта/);
  const choices = within(screen.getByRole("dialog")).getAllByRole("button");
  expect(choices[1].textContent).toContain("Задание 2");
  expect(choices[1].textContent).not.toMatch(/\d\d:\d\d/);
  expect(choices[2].textContent).toContain("09:00");
  expect(choices[3].textContent).toContain("17:30");
  fireEvent.click(choices[2]);
  expect(scope.go).toHaveBeenCalledWith("Задания", -3);
});

it("запрашивает все предметы только по кнопке и открывает задание в его курсе", async () => {
  const scope = context([assignment(1, "2028-03-15")]);
  scope.tasks[0].claims.push(proposal);
  scope.courses.push({ ...course, name: "Базы данных", id: 2 });
  const fetch = vi.fn(async () => ({
    ok: true,
    json: async () => [
      { ...scope.tasks[0], course_name: "Сети", course_id: 1 },
      {
        ...assignment(5, "2028-03-16"),
        course_name: "Базы данных",
        course_id: 2,
      },
    ],
  }));
  vi.stubGlobal("fetch", fetch);
  const view = render(panel(scope));
  expect(fetch).not.toHaveBeenCalled();
  click("Все предметы");
  const day = await screen.findByRole("button", {
    name: /16 марта .*Базы данных/,
  });
  expect(fetch).toHaveBeenCalledWith(
    "/api/v1/calendar",
    expect.objectContaining({ method: "GET" }),
  );
  fireEvent.click(day);
  expect(decodeURIComponent(location.hash)).toBe("#2/Задания/-5");
  click("Весь семестр");
  expect(screen.getByText("Все сроки")).toBeTruthy();
  fetch.mockResolvedValueOnce({ ok: true, json: async () => [] });
  view.rerender(panel({ ...scope, revision: 2 }));
  expect(
    await screen.findByText("Здесь появятся подтверждённые сроки."),
  ).toBeTruthy();
  expect(screen.queryByText("Базы данных")).toBeNull();
  click("Проверить даты этого курса");
  expect(scope.go).toHaveBeenCalledWith("Задания", 1);
  click("Этот курс");
  expect(screen.getByText("Задание 1")).toBeTruthy();
});

it("показывает карточку выбранного задания с возвратом и обрабатывает недоступную запись", () => {
  const scope = context([
    assignment(1, "2028-03-15"),
    assignment(5, "2028-03-16"),
  ]);
  const view = render(panel(scope, -5));
  expect(screen.getByText("Задание 5")).toBeTruthy();
  expect(screen.queryByText("Задание 1")).toBeNull();
  click("К календарю");
  expect(scope.go).toHaveBeenCalledWith("Задания", 4);
  click("Все задания");
  expect(scope.go).toHaveBeenCalledWith("Задания");
  view.rerender(panel(scope, -99));
  expect(screen.getByText("Задание недоступно")).toBeTruthy();
});
