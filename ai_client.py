from __future__ import annotations

import logging
from typing import Iterable

import requests

logger = logging.getLogger(__name__)


class OllamaClient:
    """
    Клиент для локального Ollama (DeepSeek / Qwen / Llama и др.).

    Общается с HTTP API Ollama (по умолчанию http://localhost:11434/api/chat).
    """

    def __init__(self, base_url: str = "http://localhost:11434", model: str = "deepseek-r1:8b"):
        self.base_url = base_url.rstrip("/")
        self.model = model

    def _build_prompt(
        self,
        title: str,
        body: str,
        examples: Iterable[str] | None = None,
    ) -> str:
        """
        Собираем текстовый промпт под стиль канала «Северный Ветер».
        """
        examples_text = ""
        if examples:
            joined = "\n\n---\n\n".join(examples)
            examples_text = (
                "Вот несколько примеров постов, которых нужно строго придерживаться "
                "по стилю, тону и структуре:\n\n"
                f"{joined}\n\n"
                "В новом тексте сохрани эту структуру и тон."
            )

        prompt = f"""
Ты редактор новостного Telegram-канала «Северный Ветер» про финансы и экономику.
Твоя задача — аккуратно ПЕРЕФОРМУЛИРОВАТЬ новость в стиле канала по чёткой структуре:
нужно сделать так, чтобы структура текста ЗАМЕТНО отличалась от структуры исходной новости:
нельзя пересказывать абзац за абзацем в том же порядке, нужно переупорядочить смысловые блоки,
при этом не искажая факты.

Требования к стилю:
- Пиши по-русски, понятно и без воды.
- Не придумывай новые факты, цифры, даты и цитаты. Используй ТОЛЬКО те данные, которые даны в тексте новости.
- Все важные числа, проценты, суммы и названия из новости нужно сохранить и явно упомянуть.
- Обязательно меняй порядок подачи информации по сравнению с оригинальной новостью, если это не ломает логику:
  можно начинать с последствий/выводов, затем вернуться к причинам и деталям.
- Не используй более одного предложения подряд, которое логически повторяет последовательность исходного текста:
  разбивай и собирай информацию в новые абзацы.
- Разрешено перефразировать фразы, объединять несколько предложений в одно, делать текст более плавным и читабельным.
- Используй СТРОГО 2 абзаца по 2–4 предложения.
- Не добавляй эмодзи в основной текст (они будут только в футере).
— Не показывай ход рассуждений, не объясняй, как ты думал. Дай сразу финальный вариант поста.

Структура результата:
1) Первая строка — ЗАГОЛОВОК, который должен быть ОБЯЗАТЕЛЬНО выделен жирным с помощью Markdown:
   **Пример заголовка**
   То есть оберни весь заголовок в двойные звёздочки ** в начале и в конце.
2) Далее СТРОГО 2 абзаца, которые пересказывают новость своими словами с ИЗМЕНЁННЫМ порядком подачи:
   - сначала можно коротко описать ключевой итог/вывод или самое важное следствие;
   - затем объяснить, что привело к этому, перечислить факты, цифры и участников;
   - не следуй порядку абзацев оригинального текста один в один.
3) В конце ОБЯЗАТЕЛЬНО добавь готовый футер СТРОГО в таком виде, не меняя текст:
📰 Наш Telegram-канал (https://t.me/nordfounders)
📰 Наша группа в ВК (https://vk.com/club235575957)

Исходные данные:
Заголовок: {title}

Текст новости:
{body}

{examples_text}

Сгенерируй только текст поста. Не добавляй никаких комментариев от себя ДО или ПОСЛЕ поста.
Факты и числа должны совпадать с новостью, структуру и порядок подачи информации нужно заметно изменить.
"""
        return prompt.strip()

    def generate_post(
        self,
        title: str,
        body: str,
        examples: Iterable[str] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 800,
    ) -> str:
        """Вызывает модель Ollama и возвращает оформленный текст поста."""
        prompt = self._build_prompt(title=title, body=body, examples=examples)

        url = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
            "stream": False,
            # Некоторые модели Ollama понимают temperature/max_tokens через опции
            "options": {
                "temperature": temperature,
                # -1 означает "без ограничения по длине", чтобы модель дописывала пост до конца
                "num_predict": -1,
            },
        }

        try:
            response = requests.post(url, json=payload, timeout=120)
        except Exception as exc:  # noqa: BLE001
            logger.error("Ollama request error: %s", exc)
            raise

        if not response.ok:
            logger.error("Ollama error %s: %s", response.status_code, response.text)
            response.raise_for_status()

        data = response.json()
        try:
            message = data.get("message") or {}
            content = message.get("content", "")
            return str(content).strip()
        except Exception as exc:  # noqa: BLE001
            logger.error("Unexpected Ollama response format: %s", data)
            raise RuntimeError("Не удалось разобрать ответ Ollama") from exc


def build_ai_client(config: dict) -> OllamaClient:
    """Фабрика клиента на основе секции [ai] в config.toml для Ollama."""
    ai_cfg = config.get("ai", {})
    provider = ai_cfg.get("provider", "ollama")
    if provider != "ollama":
        raise ValueError(f"Сейчас поддерживается только provider = 'ollama', а не '{provider}'")

    base_url = ai_cfg.get("base_url", "http://localhost:11434")
    model = ai_cfg.get("model", "deepseek-r1:8b")

    return OllamaClient(base_url=base_url, model=model)


