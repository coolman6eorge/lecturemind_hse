import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  render,
  cleanup,
  screen,
  fireEvent,
  waitFor,
  within,
} from "@testing-library/react";
import App from "../src/App";
import { bytes, date, locator, time } from "../src/core";

const course = {
  id: 1,
  name: "Теория",
  semester: "Осень 2026",
  timezone: "Europe/Moscow",
};
const lesson = {
  id: 2,
  title: "Семинар",
  day: "2026-10-10",
  clock: "10:00:00",
  source_ids: [3, 4],
  topic: "Метод",
  basis: "Имя файла",
};
const source = {
  id: 3,
  name: "Урок.mp4",
  kind: "mp4",
  lesson_ids: [2],
  duration_ms: 12000,
  state: "succeeded",
  status: "ready",
  size: 1500,
  job_id: 2,
};
const doc = {
  ...source,
  id: 4,
  name: "Чат.zip",
  kind: "telegram",
  lesson_ids: [],
};
const msg = {
  id: 5,
  text: "Отправьте ссылку",
  source_id: 4,
  current: true,
  locator: {
    type: "telegram",
    message_id: 12,
    author: "Иван",
    author_id: "usr1",
    chat_id: "abc",
    published: "2026-11-11T00:00:00Z",
  },
};
const cite = {
  fragment_id: 5,
  source_id: 4,
  locator: msg.locator,
  quote: msg.text,
};
const proposal = {
  id: 10,
  state: "pending",
  attribute: "deadline",
  value: "2026-11-15",
  precision: "date",
  reason: "Перенос",
  evidence: [cite],
};
const task = {
  id: 7,
  title: "КТ-4",
  version: 3,
  progress: "open",
  deadline: "2026-10-13",
  claims: [
    { ...proposal, state: "confirmed", id: 11, value: "2026-10-13" },
    proposal,
  ],
};
const response = {
  conversation_id: 6,
  status: "degraded",
  answer: "Ответ из текста",
  claims: [{ text: "Отправить", citations: [cite] }],
  warnings: ["Модель недоступна"],
};
const item = {
  id: 8,
  name: "Вход.mp4",
  size: 12,
  state: "review",
  reason: "Не выбран курс",
};
const calls: { path: string; body: unknown; method: string }[] = [];
let data: Record<string, unknown>;
let failure = "";
beforeEach(() => {
  failure = "";
  calls.length = 0;
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    setItem: (k: string, v: string) => store.set(k, v),
    getItem: (k: string) => store.get(k),
    clear: () => store.clear(),
    removeItem: (k: string) => store.delete(k),
  });
  localStorage.setItem("lm-session", "yes");
  history.replaceState(null, "", "/");
  window.scrollTo = vi.fn();
  window.confirm = () => true;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  data = {
    "/health/live": { demo: true },
    "/me": { login: "anna", id: 1, demo: true, ai: false },
    "/courses": [course],
    "/courses/1": course,
    "/courses/1/lessons": [lesson],
    "/courses/1/sources": [source, doc],
    "/courses/1/assignments": [task],
    "/imports": [
      { id: 20, items: [item] },
      { id: 21, course_id: 1, items: [{ ...item, state: "duplicate" }] },
    ],
    "/rules": [{ id: 1, course_id: 1, pattern: "os" }],
    "/sources/4/fragments": [msg],
    "/sources/3/fragments": [],
    "/fragments/5/context": { ...msg, nearby: [msg] },
    "/lessons/2": { ...lesson, sources: [source], summary: [cite] },
    "/assignments/7/history": [
      {
        id: 1,
        action: "confirm",
        created: "2026-10-15",
        details: { value: "13 октября" },
      },
    ],
    "/courses/1/conversations": [{ id: 6, question: "Когда?" }],
    "/conversations/6": [{ question: "Когда?", response }],
    "/courses/1/questions": response,
    "/courses/1/search": response,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, options: RequestInit) => {
      const path = url.replace("/api/v1", "").split("?")[0];
      calls.push({
        path,
        body: options.body && JSON.parse(String(options.body)),
        method: String(options.method),
      });
      const result =
        path === "/courses" && options.method === "POST"
          ? course
          : path === "/imports" && options.method === "POST"
            ? { id: 20, items: [item] }
            : data[path] || {};
      return {
        ok: path !== failure,
        status: path === failure ? 409 : 200,
        json: async () =>
          path === failure ? { message: "Обновите карточку" } : result,
      };
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const button = async (name: string | RegExp) =>
  fireEvent.click(await screen.findByRole("button", { name }));
const fill = (id: string, v: string) =>
  fireEvent.change(screen.getByLabelText(id), { target: { value: v } });
const has = (path: string) => calls.some((c) => c.path === path);
async function start(page?: string) {
  render(<App />);
  await screen.findByText("Ближайшие сроки");
  if (page) await button(page);
}
it("показывает ошибки входа, создаёт первый курс и завершает сессию", async () => {
  localStorage.clear();
  data["/courses"] = [];
  failure = "/sessions";
  render(<App />);
  fill("Логин", "anna");
  fill("Пароль", "pass");
  await button("Войти");
  await screen.findByText("Обновите карточку");
  failure = "";
  await button("Войти");
  await button("Новый курс");
  fill("Название курса", "Теория");
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Создать курс",
    }),
  );
  await screen.findByText("Ближайшие сроки");
  await button("Весь семестр");
  await screen.findByText("КТ-4");
  await button("Выйти");
  await screen.findByText("Вход в кабинет");
  expect(has("/sessions/current")).toBe(true);
});
it("передаёт версию, обрабатывает конфликт и исправление", async () => {
  await start("Задания");
  await button("Расхождения");
  failure = "/claims/10/decisions";
  await button("Принять изменение");
  await screen.findByText("Обновите карточку");
  await button("Скрыть ошибку");
  failure = "";
  await button("Исправить");
  fill("Новое значение", "2026-10-18");
  fill("Время, если известно", "10:11");
  fill("Обоснование", "Исправлено");
  await button("Сохранить исправление");
  expect(
    calls
      .filter((c) => c.path === failure || c.path === "/claims/10/decisions")
      .at(-1)?.body,
  ).toMatchObject({ version: 3, action: "correct", value: "2026-10-18T10:11" });
  await button("История решений");
  await screen.findByText("13 октября");
  fill("Статус · КТ-4", "submitted");
  expect(has("/assignments/7")).toBe(true);
  await button("Календарь");
  fill("Месяц", "2026-10");
  await button("Без даты");
  await screen.findByText("Заданий в этой выборке нет");
});
it("открывает контекст, удостоверяет автора и управляет источником", async () => {
  await start("Материалы");
  const search = await screen.findByLabelText("Найти материал");
  fireEvent.change(search, { target: { value: "чат" } });
  await button(/Чат.zip/);
  await button(/Доверять · usr1/);
  expect(has("/courses/1/trusted-authors")).toBe(true);
  await button(/Иван · №12/);
  await screen.findByText("Все фрагменты");
  expect(document.querySelector(".highlight")?.textContent).toContain(
    "Отправьте ссылку",
  );
  fireEvent.click(screen.getByText("Изменить курс и привязки"));
  fireEvent.click(await screen.findByRole("checkbox"));
  await button("Сохранить связи");
  await waitFor(() => expect(has("/sources/4/links")).toBe(true));
  await button(/Чат.zip/);
  await button("Удалить");
  expect(has("/sources/4")).toBe(true);
});
it("показывает конспект и ограничивает запрос выбранной парой", async () => {
  await start("Занятия");
  fireEvent.click(await screen.findByLabelText("Выбрать Семинар"));
  await button(/Семинар/);
  await screen.findByText("Конспект и главы");
  fireEvent.click(screen.getByText("Изменить занятие"));
  fill("Тема", "Практикум");
  await button("Сохранить");
  expect(
    calls.some((c) => c.method === "PATCH" && c.path === "/lessons/2"),
  ).toBe(true);
  await button("Вопрос по паре");
  const q = await screen.findByLabelText("Ваш вопрос");
  fireEvent.change(q, { target: { value: "Когда?" } });
  await button("Отправить");
  await screen.findByText("Модель недоступна");
  expect(
    calls.find((c) => c.path === "/courses/1/questions")?.body,
  ).toMatchObject({ lesson_ids: [2], question: "Когда?" });
  await button(/Отправьте ссылку/);
  await button("Закрыть");
  await button("Весь курс");
  await button("Поиск");
  fill("Ваш вопрос", "ссылка");
  await button("Отправить");
  await screen.findByText("Ответ из текста");
  expect(
    calls.find((c) => c.path === "/courses/1/search")?.body,
  ).not.toHaveProperty("lesson_ids");
  await button("Новая беседа");
});
it("управляет правилами и файлами во входящих", async () => {
  await start("Входящие");
  const input = await screen.findByLabelText("Назначить курс");
  fireEvent.change(input, { target: { value: "1" } });
  expect(has("/imports/20/items/8/assign")).toBe(true);
  fill("Папка или код", "os");
  await button("Добавить правило");
  await button("Удалить правило");
  expect(has("/rules/1")).toBe(true);
});
it("запрашивает предварительное распределение и завершает партию", async () => {
  data["/imports/preview"] = [
    {
      name: item.name,
      size: 12,
      course_id: 1,
      day: "2026-10-10",
      clock: "19:30:00",
      basis: "Имя файла",
    },
  ];
  const sent = vi.fn();
  class Transport {
    responseType = "json";
    status = 202;
    upload = { onprogress: vi.fn() };
    open = sent;
    onload = vi.fn();
    send() {
      this.upload.onprogress({ lengthComputable: true, loaded: 12, total: 12 });
      this.onload();
    }
  }
  vi.stubGlobal("XMLHttpRequest", Transport);
  await start("Занятия");
  await screen.findByText(/Лента занятий/);
  fireEvent.change(document.querySelector("#files")!, {
    target: { files: [new File(["abcdefghijkl"], item.name)] },
  });
  await screen.findByText(/Проверка файлов/);
  fireEvent.click(document.querySelector("summary")!);
  fill("Дата", "2026-11-12");
  fill("Начало", "13:30");
  fill("Название", "Пример");
  fill("Тема", "Проект");
  fill("Язык записи", "en");
  await button("Загрузить");
  await waitFor(() => expect(has("/imports/20/complete")).toBe(true));
  expect(sent).toHaveBeenCalledWith("PUT", "/api/v1/imports/20/items/8");
  expect(
    calls.find((c) => c.path === "/imports" && c.method === "POST")?.body,
  ).toMatchObject({
    items: [{ name: item.name, day: "2026-11-12", language: "en" }],
  });
});
it("не приписывает час неизвестной дате и сохраняет локаторы", () => {
  expect(date(null)).toBe("Без даты");
  expect(date("2026-11-15")).not.toContain("00:00");
  expect(time(3667000)).toBe("01:01:07");
  expect(locator({ type: "mp4", start_ms: 0 })).toBe("00:00");
  expect(locator({ type: "pdf", page: 2 })).toBe("Страница 2");
  expect(bytes(1048576)).toBe("1.0 МБ");
});
it("показывает каталог и открывает выбранный учебный предмет", async () => {
  data["/examples"] = [
    {
      slug: "algorithms",
      name: "Алгоритмы",
      author_id: "user81",
      semester: "Зима 2026/27",
      files: ["01 Объявления.zip"],
      update: "перенос.zip",
    },
  ];
  data["/examples/algorithms/import"] = { course_id: 1, batch_id: 2 };
  await start();
  expect(has("/examples")).toBe(false);
  await button("Примеры предметов");
  expect(
    (await screen.findByRole("link", { name: /Скачать ZIP/ })).getAttribute(
      "href",
    ),
  ).toBe("/api/v1/examples/algorithms/download");
  await button(/Открыть пример/);
  await waitFor(() => expect(has("/examples/algorithms/import")).toBe(true));
  await screen.findByRole("button", { name: "Календарь" });
  expect(screen.queryByRole("dialog")).toBeNull();
});
it("включает OpenRouter после согласия, сбрасывает ключ при выходе из режима", async () => {
  await start("Вопросы");
  await screen.findByLabelText("Провайдер LLM");
  fill("Провайдер LLM", "openrouter");
  fill("Ключ OpenRouter", "only-temporary");
  fill("Ваш вопрос", "Как устроен алгоритм?");
  const submit = screen.getByRole("button", {
    name: "Отправить",
  }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText(/Разрешаю/));
  fill("Бесплатная модель", "vendor/paid");
  expect(submit.disabled).toBe(true);
  fill("Бесплатная модель", "openrouter/free");
  await button("Проверить подключение");
  await screen.findByText(/Подключение работает/);
  await button("Отправить");
  await screen.findByText("Ответ из текста");
  expect(JSON.stringify(calls)).not.toContain("only-temporary");
  const endpoints = vi
    .mocked(fetch)
    .mock.calls.filter(
      ([, opt]) =>
        new Headers(opt?.headers).get("X-OpenRouter-Key") === "only-temporary",
    )
    .map(([url]) => url);
  expect(endpoints).toEqual([
    "/api/v1/openrouter/check",
    "/api/v1/courses/1/questions",
  ]);
  expect(calls.find((c) => c.path.endsWith("/questions"))?.body).toMatchObject({
    model: "openrouter/free",
    provider: "openrouter",
    external_consent: true,
  });
  await button("Забыть ключ");
  fill("Провайдер LLM", "openrouter");
  expect(
    (screen.getByLabelText("Ключ OpenRouter") as HTMLInputElement).value,
  ).toBe("");
  fill("Режим поиска", "text");
  expect(screen.queryByLabelText("Ключ OpenRouter")).toBeNull();
});
