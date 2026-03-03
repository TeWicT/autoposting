from __future__ import annotations

import logging
from typing import Iterable

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def _join_paragraphs(paragraphs: Iterable[str]) -> str:
    cleaned = [p.strip() for p in paragraphs if p and p.strip()]
    return "\n\n".join(cleaned)


def fetch_article_text(url: str, timeout: int = 15) -> str:
    """
    Пытается вытащить основной текст новости по ссылке.

    Алгоритм максимально простой и универсальный:
    1) Скачиваем HTML.
    2) Ищем тег <article>, внутри — все <p>.
    3) Если article нет, ищем div с классом, содержащим 'content' или 'article'.
    4) В крайнем случае берём все <p> на странице и стрижём по длине.

    Если ничего осмысленного собрать не удалось, возвращает пустую строку.
    """
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0 Safari/537.36"
                )
            },
        )
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load article %s: %s", url, exc)
        return ""

    soup = BeautifulSoup(resp.text, "html.parser")

    # 1) Пытаемся найти тег <article>
    article = soup.find("article")
    if article:
        paragraphs = [p.get_text(" ", strip=True) for p in article.find_all("p")]
        text = _join_paragraphs(paragraphs)
        if len(text) > 400:
            return text

    # 2) Ищем div с "content"/"article" в имени класса
    candidates = soup.find_all(
        "div",
        class_=lambda c: c
        and any(
            token.lower().find("content") != -1 or token.lower().find("article") != -1
            for token in c.split()
        ),
    )
    for block in candidates:
        paragraphs = [p.get_text(" ", strip=True) for p in block.find_all("p")]
        text = _join_paragraphs(paragraphs)
        if len(text) > 400:
            return text

    # 3) Фоллбэк — все <p> на странице
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    text = _join_paragraphs(paragraphs)
    if len(text) > 400:
        return text

    return ""

