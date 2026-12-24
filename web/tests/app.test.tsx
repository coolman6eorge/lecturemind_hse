import { afterEach, beforeEach, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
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

const student = {
  login: "anna",
  id: 1,
  demo: true,
  ai: false,
  llm_provider: "off",
  llm_model: null,
  embedding_provider: "off",
  asr_provider: "off",
};
const cloud = {
  ...student,
  ai: true,
  llm_provider: "openrouter",
  llm_model: "openrouter/free",
  asr_provider: "openrouter",
};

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
    "/me": student,
    "/courses": [course],
    "/courses?archived=true": [],
    "/courses/1/archive": course,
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
      const query = new URL(url, "http://localhost").searchParams;
      calls.push({
        path,
        body: options.body && JSON.parse(String(options.body)),
        method: String(options.method),
      });
      const result =
        path === "/courses" && options.method === "POST"
          ? course
          : path === "/imports" && options.method === "POST"
            ? {
                id: 20,
                items: [
                  { ...item, ...(data["/imports/preview"] as object[])[0] },
                ],
              }
            : path === "/courses" && query.get("archived") === "true"
              ? (data["/courses?archived=true"] as unknown[]).slice(
                  Number(query.get("offset")),
                  Number(query.get("offset")) + Number(query.get("limit")),
                )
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
it("перед отправкой в архив показывает курс и условия, при отмене ничего не меняет", async () => {
  await start("Материалы");
  await screen.findByLabelText("Найти материал");
  await button("Убрать курс в архив");
  const dialog = within(
    screen.getByRole("dialog", { name: "Убрать курс в архив?" }),
  );
  expect(dialog.getByText("Теория · Осень 2026")).toBeTruthy();
  expect(
    dialog.getByText(/Файлы.*сохранятся.*Обработка записей продолжится/),
  ).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Отмена" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByLabelText("Найти материал")).toBeTruthy();
  expect(calls.every((c) => c.method === "GET")).toBe(true);
});
it("архивирует выбранный курс, открывает оставшийся, при возврате переключается на восстановленный", async () => {
  const other = { ...course, id: 2, name: "Практика" };
  data["/courses"] = [course, other];
  data["/courses/2"] = other;
  for (const list of ["lessons", "sources", "assignments"])
    data["/courses/2/" + list] = [];
  history.replaceState(null, "", "/#1/Обзор/0");
  await start("Занятия");
  fireEvent.click(await screen.findByLabelText("Выбрать Семинар"));
  await button("Убрать курс в архив");
  const confirm = screen.getByRole("button", { name: "В архив" });
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await screen.findByRole("heading", { name: "Практика" });
  expect(decodeURIComponent(location.hash)).toBe("#2/Обзор/0");
  expect(screen.queryByRole("option", { name: /Теория/ })).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  data["/courses?archived=true"] = [course];
  await button("Архив курсов");
  await button(/Вернуть курс «Теория»/);
  await screen.findByRole("heading", { name: "Теория" });
  expect(decodeURIComponent(location.hash)).toBe("#1/Обзор/0");
  await button("Занятия");
  expect(
    ((await screen.findByLabelText("Выбрать Семинар")) as HTMLInputElement)
      .checked,
  ).toBe(false);
  expect(calls.filter((c) => c.method !== "GET")).toEqual([
    { path: "/courses/1/archive", method: "PUT", body: { archived: true } },
    { path: "/courses/1/archive", method: "PUT", body: { archived: false } },
  ]);
});
it("оставляет курс при ошибке и даёт вернуть его даже без активных курсов", async () => {
  data["/courses/1/sources"] = [{ ...source, state: "running" }];
  await start();
  await button("Убрать курс в архив");
  const dialog = within(screen.getByRole("dialog"));
  failure = "/courses/1/archive";
  await button("В архив");
  await dialog.findByText("Обновите карточку");
  expect(screen.getByRole("option", { name: /Теория/ })).toBeTruthy();
  failure = "";
  await button("В архив");
  await screen.findByText("Нет активных курсов");
  expect(location.hash).toBe("");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Убрать курс в архив" }),
  ).toBeNull();
  data["/courses?archived=true"] = [course];
  await button("Архив курсов");
  failure = "/courses/1/archive";
  await button(/Вернуть курс «Теория»/);
  await screen.findByText("Обновите карточку");
  failure = "";
  await button(/Вернуть курс «Теория»/);
  await screen.findByRole("heading", { name: "Теория" });
  expect(screen.getByRole("option", { name: /Теория/ })).toBeTruthy();
});
it("открывает пустой архив и получает все страницы при следующем открытии", async () => {
  data["/courses"] = [];
  data["/me"] = { ...student, demo: false };
  render(<App />);
  await button("Архив курсов");
  await screen.findByText("В архиве пока нет курсов.");
  await button("Закрыть");
  data["/courses?archived=true"] = Array.from({ length: 501 }, (_, n) => ({
    ...course,
    id: n + 1,
    name: "Предмет " + (n + 1),
  }));
  await button("Архив курсов");
  await screen.findByText("Предмет 501");
  expect(screen.getByText("Предмет 1")).toBeTruthy();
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
it("показывает сохранённую позицию аудио в списке и карточке источника", async () => {
  const stopped = {
    ...source,
    state: "failed",
    step: "parse",
    duration_ms: 3905000,
    offset_ms: 120000,
  };
  data["/courses/1/sources"] = [
    stopped,
    { ...doc, state: "running", step: "parse", offset_ms: 5000 },
  ];
  await start("Материалы");
  const progress =
    "Расшифровка · 02:00 из 01:05:05. При повторе продолжим с этой позиции.";
  await screen.findByText(progress);
  expect(screen.getAllByText(/Расшифровка ·/)).toHaveLength(1);
  await button(/Урок.mp4/);
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText(progress)).toBeTruthy();
  data["/courses/1/sources"] = [{ ...stopped, state: "running" }];
  fireEvent.click(dialog.getByRole("button", { name: "Повторить" }));
  await dialog.findByText("Расшифровка · 02:00 из 01:05:05");
  expect(screen.queryByText(progress)).toBeNull();
  expect(has("/jobs/2/retry")).toBe(true);
});
it("показывает прогресс в очереди только при разборе записи с корректным смещением", async () => {
  const video = {
    ...item,
    state: "accepted",
    step: "parse",
    job_state: "cancelled",
    duration_ms: 60000,
    offset_ms: 20000,
  };
  data["/imports"] = [
    {
      id: 21,
      course_id: 1,
      items: [
        video,
        { ...video, id: 9, step: "extract" },
        { ...video, id: 10, offset_ms: 70000 },
        { ...video, id: 11, offset_ms: null },
        { ...video, id: 12, job_state: "running", offset_ms: 40000 },
      ],
    },
  ];
  await start("Занятия");
  await screen.findByText(
    "Расшифровка · 00:20 из 01:00. При повторе продолжим с этой позиции.",
  );
  expect(screen.getByText("Расшифровка · 00:40 из 01:00")).toBeTruthy();
  expect(screen.getAllByText(/Расшифровка ·/)).toHaveLength(2);
});
const analysisWarning =
  "Ответ OpenRouter не прошёл проверку формата. Материал дополнительно разобран правилами.";
it("повторяет анализ сохранённого текста один раз и показывает состояние задачи", async () => {
  data["/me"] = cloud;
  data["/courses/1/sources"] = [
    { ...doc, error: analysisWarning, analysis_fallback: true },
    { ...source, error: "Векторный поиск недоступен." },
  ];
  await start("Материалы");
  const retry = await screen.findByRole("button", {
    name: "Повторить анализ",
    description: /Фрагменты текста снова отправятся в OpenRouter/,
  });
  expect(screen.getByText("Неполный анализ")).toBeTruthy();
  expect(has("/jobs/2/retry")).toBe(false);
  data["/courses/1/sources"] = [{ ...doc, state: "queued" }];
  fireEvent.click(retry);
  fireEvent.click(retry);
  await screen.findByText("В очереди");
  expect(calls.filter((c) => c.path === "/jobs/2/retry")).toEqual([
    { path: "/jobs/2/retry", method: "POST", body: undefined },
  ]);
  expect(screen.queryByText(analysisWarning)).toBeNull();
  expect(screen.queryByText("Неполный анализ")).toBeNull();
  await button("Отменить");
  expect(has("/jobs/2/cancel")).toBe(true);
});
it("повторяет анализ из очереди загрузок и убирает предупреждение после успеха", async () => {
  data["/me"] = cloud;
  const file = {
    ...item,
    state: "accepted",
    job_state: "succeeded",
    job_id: 8,
  };
  const batch = { id: 21, course_id: 1 };
  data["/imports"] = [
    {
      ...batch,
      items: [{ ...file, error: analysisWarning, analysis_fallback: true }],
    },
  ];
  await start("Занятия");
  await screen.findByText(analysisWarning);
  data["/imports"] = [{ ...batch, items: [file] }];
  await button("Повторить анализ");
  await waitFor(() => expect(screen.queryByText(analysisWarning)).toBeNull());
  expect(has("/jobs/8/retry")).toBe(true);
  expect(screen.queryByText("Повторить анализ")).toBeNull();
});
it("без OpenRouter позволяет повторить только неудачные или отменённые задачи", async () => {
  data["/courses/1/sources"] = [
    { ...doc, error: analysisWarning, analysis_fallback: true },
    { ...source, state: "failed", status: "failed" },
  ];
  await start("Материалы");
  await screen.findByText(analysisWarning);
  expect(screen.queryByText("Повторить анализ")).toBeNull();
  await button("Повторить");
  expect(has("/jobs/2/retry")).toBe(true);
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
it("повторно принимает тот же ZIP Telegram и убирает ошибку первой передачи", async () => {
  const zip = new File(["учебный архив"], "Переписка.zip", {
    type: "application/zip",
  });
  const upload = { ...item, name: zip.name, size: zip.size, course_id: 1 };
  data["/imports/preview"] = [upload];
  const reason = "Вложенный архив";
  const sent = vi.fn();
  class Transport {
    upload = { onprogress: vi.fn() };
    open = sent;
    status = 0;
    response = { message: reason };
    onload = vi.fn();
    send() {
      const failed = sent.mock.calls.length === 1;
      this.status = failed ? 422 : 202;
      data["/imports"] = [
        {
          id: 20,
          course_id: 1,
          items: [{ ...upload, state: failed ? "failed" : "accepted", reason }],
        },
      ];
      this.onload();
    }
  }
  vi.stubGlobal("XMLHttpRequest", Transport);
  const user = userEvent.setup();
  await start("Занятия");
  await screen.findByText(/Из ZIP-экспорта Telegram читаем только текст/);
  await user.upload(document.querySelector('input[accept=".zip"]')!, zip);
  await button("Загрузить");
  expect((await screen.findByRole("alert")).textContent).toContain(reason);
  await user.upload(await screen.findByLabelText("Выбрать заново"), zip);
  await screen.findByText("Принято");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByText(reason)).toBeNull();
  expect(sent.mock.calls).toEqual([
    ["PUT", "/api/v1/imports/20/items/8"],
    ["PUT", "/api/v1/imports/20/items/8"],
  ]);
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
it("принимает настройки OpenRouter с сервера и отправляет вопросы без ключа и параметров провайдера", async () => {
  data["/me"] = cloud;
  const question = "Как устроен алгоритм?";
  data["/conversations/6"] = [
    {
      question,
      response: {
        ...response,
        generated: true,
        status: "answered",
        warnings: [],
        provider: cloud.llm_provider,
        model: cloud.llm_model,
      },
    },
  ];
  await start("Вопросы");
  await screen.findByLabelText("Ваш вопрос");
  expect(screen.getByText("OpenRouter")).toBeTruthy();
  expect(screen.getByRole("note").textContent).toContain("цитаты");
  expect(screen.queryByLabelText("Провайдер LLM")).toBeNull();
  expect(screen.queryByLabelText("Ключ OpenRouter")).toBeNull();
  expect(screen.queryByLabelText("Бесплатная модель")).toBeNull();
  expect(screen.queryByText("Проверить подключение")).toBeNull();
  fill("Ваш вопрос", question);
  await button("Отправить");
  await screen.findByText("OpenRouter · openrouter/free");
  expect(calls.find((c) => c.path.endsWith("/questions"))?.body).toEqual({
    question,
    mode: "hybrid",
    include_general: false,
  });
  await button("Поиск");
  expect(screen.getByRole("note").textContent).toContain("OpenRouter");
  fill("Режим поиска", "text");
  expect(screen.queryByRole("note")).toBeNull();
  fill("Ваш вопрос", "ключ");
  await button("Отправить");
  await screen.findByText("Модель недоступна");
  expect(calls.find((c) => c.path.endsWith("/search"))?.body).toEqual({
    question: "ключ",
    mode: "text",
    include_general: false,
  });
  expect(has("/openrouter/check")).toBe(false);
  for (const [url, options] of vi.mocked(fetch).mock.calls) {
    expect(String(url)).toMatch(/^\/api\/v1\//);
    expect(new Headers(options?.headers).has("X-OpenRouter-Key")).toBe(false);
  }
});
it("до загрузки и импорта примеров предупреждает о передаче текста и аудио", async () => {
  data["/me"] = cloud;
  data["/examples"] = [];
  await start("Занятия");
  const content = "в OpenRouter фрагменты текста и аудио из видеозаписей";
  expect((await screen.findByRole("note")).textContent).toContain(content);
  await button("Примеры предметов");
  expect(
    within(await screen.findByRole("dialog")).getByRole("note").textContent,
  ).toContain(content);
});
it("различает удалённый индекс и локальное распознавание", async () => {
  data["/me"] = {
    ...student,
    embedding_provider: "openrouter",
    asr_provider: "local",
  };
  await start("Входящие");
  const note = (await screen.findByRole("note")).textContent;
  expect(note).toContain("фрагменты текста");
  expect(note).toContain("Речь распознаётся локально");
  expect(note).not.toContain("аудио");
  await button("Вопросы");
  await screen.findByLabelText("Ваш вопрос");
  expect(screen.getByRole("note").textContent).toContain("текст запроса");
});
it("для локального профиля скрывает предупреждения о внешнем сервисе", async () => {
  data["/me"] = {
    ...student,
    ai: true,
    llm_provider: "local",
    embedding_provider: "local",
    asr_provider: "local",
  };
  await start("Занятия");
  await screen.findByText("Выбрать файлы");
  expect(screen.getByText("Локальные модели")).toBeTruthy();
  expect(screen.queryByRole("note")).toBeNull();
  await button("Вопросы");
  await screen.findByLabelText("Ваш вопрос");
  expect(screen.queryByText(/OpenRouter/)).toBeNull();
});
it("в базовом режиме подсказывает, как приложить расшифровку", async () => {
  await start("Занятия");
  expect((await screen.findByRole("note")).textContent).toContain(
    "Распознавание речи отключено",
  );
  expect(screen.getByText("Базовый режим")).toBeTruthy();
});
