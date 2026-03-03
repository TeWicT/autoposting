from __future__ import annotations

import logging
from typing import Iterable

import requests

logger = logging.getLogger(__name__)


class YandexGPTClient:
    """
    Минимальный клиент для YandexGPT через Yandex Cloud Foundation Models.

    Документация:
    https://cloud.yandex.ru/docs/foundation-models/
    """

    def __init__(self, api_key: str, folder_id: str, model: str = "yandexgpt-lite"):
        self.api_key = api_key
        self.folder_id = folder_id
        # Модель можно будет вынести в конфиг при необходимости
        self.model = model
        # Endpoint для текстовой генерации
        self.endpoint = (
            "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
        )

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
        """Вызывает YandexGPT и возвращает оформленный текст поста."""
        prompt = self._build_prompt(title=title, body=body, examples=examples)

        headers = {
            "Authorization": f"Api-Key {self.api_key}",
            "Content-Type": "application/json",
            "x-folder-id": self.folder_id,
        }

        # Согласно документации Yandex Cloud, указываем версию модели /latest
        model_uri = f"gpt://{self.folder_id}/{self.model}/latest"

        payload = {
            "modelUri": model_uri,
            "completionOptions": {
                "stream": False,
                "temperature": temperature,
                "maxTokens": max_tokens,
            },
            "messages": [
                {
                    "role": "user",
                    "text": prompt,
                }
            ],
        }

        response = requests.post(self.endpoint, json=payload, headers=headers, timeout=60)

        # Если Яндекс вернул 4xx/5xx — логируем тело ответа, чтобы было понятно, что не так
        if not response.ok:
            logger.error(
                "YandexGPT error %s: %s", response.status_code, response.text
            )
            response.raise_for_status()

        data = response.json()

        try:
            text = data["result"]["alternatives"][0]["message"]["text"]
        except (KeyError, IndexError) as exc:
            logger.error("Unexpected YandexGPT response format: %s", data)
            raise RuntimeError("Не удалось разобрать ответ YandexGPT") from exc

        return text.strip()


def build_ai_client(config: dict) -> YandexGPTClient:
    """Фабрика клиента на основе секции [ai] в config.toml."""
    ai_cfg = config.get("ai", {})
    provider = ai_cfg.get("provider", "yandexgpt")
    if provider != "yandexgpt":
        raise ValueError(f"Сейчас поддерживается только provider = 'yandexgpt', а не '{provider}'")

    api_key = ai_cfg.get("api_key")
    folder_id = ai_cfg.get("folder_id")

    if not api_key or not folder_id:
        raise RuntimeError(
            "В секции [ai] config.toml нужно указать api_key и folder_id для YandexGPT"
        )

    return YandexGPTClient(api_key=api_key, folder_id=folder_id)

