import { useEffect, useState } from "react";
import {
  Database,
  Download,
  GitBranch,
  PanelsTopLeft,
  CalendarClock,
} from "lucide-react";
import { api, apiBase, Dialog, message, type User } from "./core";
import { ImportNotice } from "./Processing";
import "./examples.css";

type Example = {
  slug: string;
  name: string;
  semester: string;
  author_id: string;
  files: string[];
  update: string | null;
};
const themes = {
  algorithms: {
    Icon: GitBranch,
    topic: "Двоичный поиск и сортировка вставками",
  },
  databases: {
    Icon: Database,
    topic: "Первичный ключ и связи между таблицами",
  },
  design: {
    Icon: PanelsTopLeft,
    topic: "Подписи полей и сообщения об ошибках",
  },
};

export function Examples({
  user,
  close,
  onOpen,
}: {
  user: User;
  close: () => void;
  onOpen: (id: number) => Promise<void>;
}) {
  const [items, setItems] = useState<Example[]>([]);
  const [error, setError] = useState("");
  const [busy, working] = useState("");
  useEffect(() => {
    api<Example[]>("/examples")
      .then(setItems)
      .catch((e) => setError(message(e)));
  }, []);
  async function add(subjects: Example[]) {
    setError("");
    try {
      let first = 0;
      for (const s of subjects) {
        working(s.name);
        const { course_id } = await api<{ course_id: number }>(
          `/examples/${s.slug}/import`,
          "POST",
        );
        first ||= course_id;
      }
      await onOpen(first);
    } catch (e) {
      setError(message(e));
    } finally {
      working("");
    }
  }
  return (
    <Dialog
      title="Примеры предметов"
      close={() => {
        if (!busy) close();
      }}
    >
      <div className="examples">
        <p>
          В каждом предмете две записи на русском, конспект, практикум и
          объявления преподавателя. После обработки откройте «Задания» и
          подтвердите сроки для календаря.
        </p>
        <ImportNotice user={user} />
        {error && <p role="alert">{error}</p>}
        {busy && <p role="status">Добавляем «{busy}»…</p>}
        {!items.length && !error && <p role="status">Открываем каталог…</p>}
        <div className="exampleCards">
          {items.map((item) => {
            const { Icon, topic } =
              themes[item.slug as keyof typeof themes] ?? themes.algorithms;
            return (
              <section key={item.slug} className={item.slug}>
                <span className="subjectIcon">
                  <Icon size={22} />
                </span>
                <h3>{item.name}</h3>
                <p>{topic}</p>
                <small>
                  {item.files.length} файлов · {item.author_id}
                </small>
                <button
                  disabled={!!busy}
                  onClick={() => add([item])}
                  aria-label={"Открыть пример «" + item.name + "»"}
                >
                  Открыть пример
                </button>
                <a
                  href={apiBase + "/examples/" + item.slug + "/download"}
                  download
                  aria-label={"Скачать ZIP «" + item.name + "»"}
                >
                  <Download size={16} /> Скачать ZIP
                </a>
              </section>
            );
          })}
        </div>
        {items.length > 0 && (
          <div className="between">
            <small>
              {items[0].semester} · При повторном открытии сохраняется ваш
              прогресс
            </small>
            <button
              className="primary"
              disabled={!!busy}
              onClick={() => add(items)}
            >
              Добавить все предметы
            </button>
          </div>
        )}
        <details>
          <summary>Как загрузить файлы вручную и проверить перенос?</summary>
          <ol>
            <li>
              Скачайте ZIP предмета и распакуйте его один раз. Вложенный «01
              Объявления.zip» оставьте целым.
            </li>
            <li>
              Создайте курс с новым названием, например «Мои алгоритмы».
              Откройте «Занятия» → «Выбрать файлы» и загрузите все пять файлов с
              языком «Русский».
            </li>
            <li>
              В «Материалах» откройте объявления и нажмите «Доверять» рядом с ID
              автора с карточки выше. В «Заданиях» проверьте цитаты и
              подтвердите даты.
            </li>
          </ol>
          {items
            .filter((i) => i.update)
            .map((i) => (
              <p key={i.slug}>
                <a href={apiBase + "/examples/" + i.slug + "/update"} download>
                  <CalendarClock size={17} />
                  Перенос КТ-1 · {i.name}
                </a>{" "}
                — загрузите этот архив отдельно в тот же курс после
                подтверждения первого срока.
              </p>
            ))}
        </details>
      </div>
    </Dialog>
  );
}
