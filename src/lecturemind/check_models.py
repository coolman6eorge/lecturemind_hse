"""Проверка выбранных моделей. Внешний запрос только по явной команде администратора."""

import argparse

from . import ai, openrouter, providers


def check(probe: bool = False) -> None:
    config = openrouter.settings()
    if probe and not config.remote:
        raise SystemExit("Для проверки OpenRouter выберите LM_LLM_PROVIDER=openrouter.")
    print(
        f"Языковая модель: {config.llm_provider} {config.llm_model}. "
        f"Речь: {config.asr_provider}. Векторы: {config.embedding_provider}."
    )
    if not probe and config.asr_provider == "local":
        ai._load_asr(ai._root())
    if not probe and config.embedding_provider == "local":
        if len(providers.embed(["Источник"])[0]) != 384:
            raise SystemExit("Не удалось проверить размерность векторов.")
    if config.llm_provider == "local" or probe:
        try:
            selected = providers.generate("Какое кодовое слово?", {"1": "Кодовое слово — яблоко."})
        except openrouter.Unavailable as exc:
            raise SystemExit(str(exc)) from None
        if selected != ["1"]:
            raise SystemExit("Модель не выбрала контрольный фрагмент.")
        print("Проверка языковой модели пройдена.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Отправить тестовую фразу OpenRouter")
    check(parser.parse_args().probe)
