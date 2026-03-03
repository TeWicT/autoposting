from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Iterable, List

import feedparser

logger = logging.getLogger(__name__)


@dataclass
class NewsItem:
    source: str
    title: str
    link: str
    summary: str
    published: dt.datetime | None


# Базовый набор RSS-лент по финансам/экономике.
# Некоторые издания сейчас плохо отдают специализированные RSS по экономике,
# поэтому используем проверенные общие ленты и фильтрацию по заголовкам позже.
DEFAULT_FEEDS: dict[str, str] = {
    "Интерфакс": "https://www.interfax.ru/rss.asp",
    "Лента.ру": "https://lenta.ru/rss",
    "Коммерсантъ": "https://www.kommersant.ru/RSS/news.xml",
}

# Ключевые слова для отбора экономических/финансовых новостей
ECON_KEYWORDS = [
    "экономик",
    "инфляц",
    "ставк",
    "банк",
    "ЦБ",
    "ключев",
    "рубл",
    "валют",
    "доллар",
    "юан",
    "нефть",
    "газ",
    "бирж",
    "рынок",
    "бизнес",
    "финанс",
    "инвест",
]


def _parse_date(entry) -> dt.datetime | None:
    """Пытаемся аккуратно вытащить дату из RSS-элемента."""
    for key in ("published_parsed", "updated_parsed"):
        struct = getattr(entry, key, None)
        if struct:
            try:
                return dt.datetime(*struct[:6], tzinfo=dt.timezone.utc)
            except TypeError:
                continue
    return None


def fetch_feed(url: str, source_name: str) -> List[NewsItem]:
    """Загружает одну RSS-ленту и возвращает список новостей."""
    parsed = feedparser.parse(url)
    items: List[NewsItem] = []

    for entry in parsed.entries:
        title = getattr(entry, "title", "").strip()
        link = getattr(entry, "link", "").strip()

        # Пытаемся взять максимально полное описание:
        # 1) content[0].value, если есть
        # 2) summary
        full_text = ""
        content_list = getattr(entry, "content", None)
        if content_list and isinstance(content_list, list) and content_list:
            full_text = str(content_list[0].get("value", "")).strip()
        if not full_text:
            full_text = getattr(entry, "summary", "").strip()

        summary = full_text
        published = _parse_date(entry)

        if not title or not link:
            continue

        items.append(
            NewsItem(
                source=source_name,
                title=title,
                link=link,
                summary=summary,
                published=published,
            )
        )

    logger.info("Fetched %d items from '%s'", len(items), source_name)
    return items


def fetch_all(feeds: dict[str, str] | None = None) -> List[NewsItem]:
    """Собирает новости со всех заданных RSS-лент (без фильтрации)."""
    feeds = feeds or DEFAULT_FEEDS
    all_items: List[NewsItem] = []
    for name, url in feeds.items():
        try:
            all_items.extend(fetch_feed(url, name))
        except Exception:  # noqa: BLE001
            logger.exception("Failed to fetch feed %s", url)
    # Сортируем по дате (свежие сверху), если даты нет — в конец
    all_items.sort(key=lambda x: x.published or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
    return all_items


def filter_economy(items: Iterable[NewsItem]) -> List[NewsItem]:
    """Оставляем только новости, которые похожи на экономические/финансовые."""
    result: List[NewsItem] = []
    for item in items:
        text = f"{item.title} {item.summary}".lower()
        if any(kw.lower() in text for kw in ECON_KEYWORDS):
            result.append(item)
    return result


def format_brief_list(items: Iterable[NewsItem], limit: int = 10) -> str:
    """
    Краткий список новостей для Telegram:
    - нумерация
    - источник
    - заголовок.
    """
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        if idx > limit:
            break
        date_str = item.published.astimezone().strftime("%d.%m %H:%M") if item.published else ""
        # Добавляем в конце ссылку на оригинальную новость
        link_part = f"\n   {item.link}" if item.link else ""
        lines.append(
            f"{idx}. [{item.source}] {item.title} {f'({date_str})' if date_str else ''}{link_part}"
        )
    if not lines:
        return "Новостей не найдено."
    return "\n".join(lines)


