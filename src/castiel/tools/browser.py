from castiel.config.external import external_search_paths
import os
import re
import urllib.parse
import webbrowser


_SITE_URLS = {
    "minecraft": "https://www.minecraft.net/",
    "майнкрафт": "https://www.minecraft.net/",
    "майнкрафта": "https://www.minecraft.net/",
    "майкрафт": "https://www.minecraft.net/",
    "майкрафта": "https://www.minecraft.net/",
    "youtube": "https://www.youtube.com/",
    "ютуб": "https://www.youtube.com/",
    "google": "https://www.google.com/",
    "гугл": "https://www.google.com/",
    "яндекс": "https://ya.ru/",
    "yandex": "https://ya.ru/",
    "вк": "https://vk.com/",
    "вконтакте": "https://vk.com/",
    "почта": "https://mail.google.com/",
    "гитхаб": "https://github.com/",
    "github": "https://github.com/",
    "твич": "https://www.twitch.tv/",
    "википедия": "https://ru.wikipedia.org/",
    "переводчик": "https://translate.google.com/",
    "карты": "https://yandex.ru/maps/",
    "погода": "https://yandex.ru/pogoda/",
    "chatgpt": "https://chatgpt.com/",
    "клод": "https://claude.ai/",
    "кинопоиск": "https://www.kinopoisk.ru/",
    "авито": "https://www.avito.ru/",
    "озон": "https://www.ozon.ru/",
    "вайлдберриз": "https://www.wildberries.ru/",
}
_DOMAIN = re.compile(r"(?i)^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}(?:/[^\s]*)?$")


def _open_url(url: str, action: str) -> str | None:
    if os.name != "nt":
        return "Открытие системного браузера доступно только в Windows."

    try:
        with external_search_paths():
            opened = webbrowser.open_new(url)
            if not opened:
                opened = webbrowser.open_new(url)
    except (OSError, webbrowser.Error) as exc:
        return f"Не удалось {action} в браузере по умолчанию: {exc}"

    if not opened:
        return "Windows не смогла открыть браузер по умолчанию."
    return None


def open_default_browser(url: str = "https://") -> str:
    """Ask Windows to open a URL through the user's default browser."""
    error = _open_url(url, "открыть страницу")
    if error:
        return error
    return "Открываю браузер по умолчанию."


def search_web(query: str) -> str:
    query = query.strip()
    if not query:
        return "Напиши, что найти в интернете."
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
    error = _open_url(url, "открыть поиск")
    if error:
        return error
    return f"Ищу в интернете: «{query}»."


def search_images(query: str) -> str:
    query = query.strip()
    if not query:
        return "Напиши, какие изображения найти."
    url = "https://www.google.com/search?tbm=isch&q=" + urllib.parse.quote_plus(query)
    error = _open_url(url, "открыть поиск изображений")
    if error:
        return error
    return f"Ищу изображения: «{query}»."


def open_website(site_name: str) -> str:
    site_name = site_name.strip().strip(" .,:;!?\"'«»")
    if not site_name:
        return "Укажи название сайта, который нужно открыть."

    if site_name.casefold().startswith(("https://", "http://")):
        parsed = urllib.parse.urlsplit(site_name)
        url = site_name if parsed.scheme in {"http", "https"} and parsed.netloc else None
    elif _DOMAIN.fullmatch(site_name):
        url = "https://" + site_name
    else:
        normalized = " ".join(re.sub(r"[^\w]+", " ", site_name.casefold().replace("ё", "е")).split())
        url = _SITE_URLS.get(normalized)

    if url is not None:
        error = _open_url(url, "открыть сайт")
        if error:
            return error
        return f"Открываю сайт «{site_name}»."

    query = urllib.parse.quote_plus(f"{site_name} официальный сайт")
    url = f"https://www.google.com/search?btnI=I&q={query}"
    error = _open_url(url, "найти сайт")
    if error:
        return error
    return f"Ищу официальный сайт «{site_name}» и открываю первый результат."
