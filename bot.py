import logging
import tomllib
from pathlib import Path
from typing import List

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from ai_client import build_ai_client
from news_collector import fetch_all, format_brief_list, filter_economy, NewsItem
from page_extractor import fetch_article_text


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.toml"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.toml"


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Ключи для хранения состояния выбора новостей в user_data
UD_KEY_ITEMS = "econ_selection_items"
UD_KEY_ACTIVE = "econ_selection_active"


def load_config() -> dict:
    """
    Загружает конфиг из config.toml.
    Если файла нет, подсказывает скопировать config.example.toml.
    """
    if not CONFIG_PATH.exists():
        raise RuntimeError(
            f"Файл {CONFIG_PATH.name} не найден. "
            f"Скопируйте {CONFIG_EXAMPLE_PATH.name} в {CONFIG_PATH.name} "
            f"и заполните токены."
        )

    with CONFIG_PATH.open("rb") as f:
        return tomllib.load(f)


def split_long_text(text: str, chunk_size: int = 3500) -> List[str]:
    """
    Делит длинный текст на несколько сообщений, не превышающих лимит Telegram (~4096).
    Старается резать по границам строк.
    """
    if len(text) <= chunk_size:
        return [text]

    parts: List[str] = []
    current = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if current_len + len(line) > chunk_size and current:
            parts.append("".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += len(line)
    if current:
        parts.append("".join(current))
    return parts


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Приветственное сообщение и краткое описание возможностей бота."""
    user = update.effective_user
    text = (
        "Привет! Я бот канала «Северный Ветер».\n\n"
        "Пока я умею только отвечать на базовые команды.\n"
        "Скоро добавим:\n"
        "— сбор экономических новостей,\n"
        "— выбор 7 новостей на неделю,\n"
        "— оформление текста под стиль канала,\n"
        "— автопубликацию постов в канал."
    )
    await update.message.reply_text(text)
    logger.info("Handled /start for user %s", user.id if user else "unknown")


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Проверка, что бот жив."""
    await update.message.reply_text("pong")


async def latest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Показывает краткий список свежих новостей из нескольких RSS-источников.

    Пока без сохранения в базу и выбора — просто чтобы вы видели, что бот
    умеет собирать экономические новости.
    """
    await update.message.reply_text("Собираю свежие новости, подождите...")

    items = fetch_all()
    text = format_brief_list(items, limit=10)

    await update.message.reply_text(text)


async def latest_econ(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Показывает список свежих новостей, отфильтрованных по экономике/финансам.
    """
    await update.message.reply_text(
        "Собираю экономические новости, подождите...\n"
        "Можно указать количество, например: /econ 20 (по умолчанию 30)."
    )

    # Пытаемся считать лимит из аргумента команды: /econ 20
    try:
        limit = int(context.args[0]) if context.args else 30
    except (ValueError, IndexError):
        limit = 30

    # Без фанатизма, чтобы не слать километровые сообщения
    limit = max(5, min(limit, 50))

    all_items = fetch_all()
    econ_items = filter_economy(all_items)
    text = format_brief_list(econ_items, limit=limit)

    await update.message.reply_text(text)


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Запускает сценарий выбора новостей на неделю.

    1) Показывает список экономических новостей (до 30 штук).
    2) Сохраняет их в user_data.
    3) Просит отправить номера выбранных новостей (до 7 штук).
    """
    await update.message.reply_text(
        "Собираю экономические новости для недели, подождите..."
    )

    all_items = fetch_all()
    econ_items: List[NewsItem] = filter_economy(all_items)

    if not econ_items:
        await update.message.reply_text("Не нашёл экономических новостей.")
        return

    # Ограничим список, чтобы было удобно выбирать
    max_list = 30
    econ_items = econ_items[:max_list]

    context.user_data[UD_KEY_ITEMS] = econ_items
    context.user_data[UD_KEY_ACTIVE] = True

    text = format_brief_list(econ_items, limit=len(econ_items))
    text += (
        "\n\nПришлите номера новостей, которые хотите взять на неделю "
        "(до 7 штук), через пробел.\n"
        "Например: 1 3 5 7 9 12 15"
    )
    # Текст может быть длинным, поэтому режем его на несколько сообщений
    for chunk in split_long_text(text):
        await update.message.reply_text(chunk)


async def handle_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Обрабатывает ответ с номерами новостей, когда активен режим выбора.
    """
    if not context.user_data.get(UD_KEY_ACTIVE):
        # Если режим выбора не активен — просто игнорируем, чтобы не мешать
        return

    items: List[NewsItem] = context.user_data.get(UD_KEY_ITEMS) or []
    if not items:
        await update.message.reply_text("Список новостей не найден, попробуйте снова команду /week.")
        context.user_data[UD_KEY_ACTIVE] = False
        return

    raw = (update.message.text or "").strip()
    if not raw:
        await update.message.reply_text("Не вижу номеров. Пришлите, например: 1 2 3 4 5 6 7")
        return

    try:
        nums = [int(x) for x in raw.replace(",", " ").split()]
    except ValueError:
        await update.message.reply_text("Используйте только номера через пробел. Например: 1 3 5 7")
        return

    # Убираем дубликаты и ограничиваем 7 новостями
    unique_nums: List[int] = []
    for n in nums:
        if n not in unique_nums:
            unique_nums.append(n)
    unique_nums = unique_nums[:7]

    if not unique_nums:
        await update.message.reply_text("Не удалось распознать номера. Попробуйте ещё раз.")
        return

    # Проверяем границы
    bad = [n for n in unique_nums if n < 1 or n > len(items)]
    if bad:
        await update.message.reply_text(
            f"Некоторые номера вне диапазона 1..{len(items)}: {', '.join(map(str, bad))}"
        )
        return

    # Получаем выбранные новости
    selected: List[NewsItem] = [items[n - 1] for n in unique_nums]

    # Снимаем флаг выбора, чтобы не ловить следующие сообщения
    context.user_data[UD_KEY_ACTIVE] = False

    await update.message.reply_text(
        "Готовлю черновики постов по выбранным новостям через YandexGPT. "
        "Это может занять немного времени."
    )

    config = load_config()
    ai_client = build_ai_client(config)

    for idx, news in enumerate(selected, start=1):
        # Пытаемся вытащить полный текст новости по ссылке.
        full_text = ""
        if news.link:
            full_text = fetch_article_text(news.link)

        # Если по ссылке ничего полезного не нашли — используем текст из RSS.
        base_text = full_text or news.summary

        # Формируем сырой текст новости для ИИ: основной текст + ссылка
        body_parts = [base_text]
        if news.link:
            body_parts.append(f"Источник: {news.link}")
        body = "\n\n".join([p for p in body_parts if p])

        try:
            post_text = ai_client.generate_post(title=news.title, body=body, examples=None)
        except Exception as exc:  # noqa: BLE001
            logger.exception("AI generation failed for news '%s'", news.title)
            await update.message.reply_text(
                f"Не удалось оформить новость «{news.title}»: {exc}"
            )
            continue

        await update.message.reply_text(f"Пост {idx}:\n\n{post_text}")


async def style_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Черновая команда для теста YandexGPT.

    Использование:
    1) Напишите боту или перешлите новость в формате:
       Первая строка — заголовок
       Далее один или несколько абзацев текста.
    2) Ответьте на это сообщение командой /style
    Бот вернёт оформленный пост в стиле канала.
    """
    if not update.message or not update.message.reply_to_message:
        await update.message.reply_text(
            "Чтобы оформить текст, ответьте командой /style на сообщение с новостью "
            "(первая строка — заголовок, дальше текст)."
        )
        return

    original = update.message.reply_to_message.text or ""
    if not original.strip():
        await update.message.reply_text("В исходном сообщении нет текста.")
        return

    lines = original.strip().splitlines()
    title = lines[0].strip()
    body = "\n".join(lines[1:]).strip() or title

    config = load_config()
    ai_client = build_ai_client(config)

    await update.message.reply_text("Формирую текст поста через YandexGPT, подождите...")

    try:
        post_text = ai_client.generate_post(title=title, body=body, examples=None)
    except Exception as exc:  # noqa: BLE001
        logger.exception("AI generation failed")
        await update.message.reply_text(f"Не удалось получить ответ от YandexGPT: {exc}")
        return

    await update.message.reply_text(post_text)


def main() -> None:
    config = load_config()
    bot_token = config["telegram"]["bot_token"]

    application = Application.builder().token(bot_token).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("ping", ping))
    application.add_handler(CommandHandler("latest", latest))
    application.add_handler(CommandHandler("econ", latest_econ))
    application.add_handler(CommandHandler("week", week))
    application.add_handler(CommandHandler("style", style_demo))
    # Любой текст, когда активен выбор, воспринимаем как список номеров
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_selection)
    )

    logger.info("Bot starting...")
    application.run_polling()


if __name__ == "__main__":
    main()

