import { Info } from "lucide-react";
import type { User } from "./core";

type Props = { user: User };

export function ServerMode({ user }: Props) {
  const providers = [
    user.llm_provider,
    user.embedding_provider,
    user.asr_provider,
  ];
  const name = providers.includes("openrouter")
    ? "OpenRouter"
    : providers.includes("local")
      ? "Локальные модели"
      : "Базовый режим";
  return (
    <small>
      <span className="dot" />
      {name}
    </small>
  );
}

function Notice({ children }: { children: string }) {
  return (
    <small className="processingNotice" role="note">
      <Info size={16} aria-hidden />
      {children}
    </small>
  );
}

export function ImportNotice({ user }: Props) {
  const text =
    user.llm_provider === "openrouter" ||
    user.embedding_provider === "openrouter";
  const audio = user.asr_provider === "openrouter";
  const messages: string[] = [];
  if (text || audio) {
    const data = [text && "фрагменты текста", audio && "аудио из видеозаписей"]
      .filter(Boolean)
      .join(" и ");
    messages.push(
      "Сервер передаст в OpenRouter " +
        data +
        ". Загружайте только материалы, которые разрешено передавать внешнему сервису.",
    );
  }
  if (user.asr_provider === "off") {
    messages.push(
      "Распознавание речи отключено. Для поиска по видео приложите расшифровку TXT, SRT или VTT.",
    );
  } else if (text && user.asr_provider === "local") {
    messages.push("Речь распознаётся локально.");
  }
  return messages.length ? <Notice>{messages.join(" ")}</Notice> : null;
}

export function QuestionNotice({ user }: Props) {
  if (user.llm_provider === "openrouter") {
    return (
      <Notice>
        При гибридном поиске сервер может передать ваш запрос и цитаты из
        выбранных материалов в OpenRouter.
      </Notice>
    );
  }
  if (user.embedding_provider === "openrouter") {
    return (
      <Notice>
        Для поиска сервер может передать текст запроса в OpenRouter.
      </Notice>
    );
  }
  return null;
}
