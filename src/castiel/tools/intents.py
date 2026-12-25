import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class OpenAppIntent:
    name: str


@dataclass(frozen=True)
class OpenLocationIntent:
    name: str


@dataclass(frozen=True)
class OpenFileIntent:
    path: str


@dataclass(frozen=True)
class OpenBrowserIntent:
    pass


@dataclass(frozen=True)
class WebSearchIntent:
    query: str


@dataclass(frozen=True)
class ImageSearchIntent:
    query: str


@dataclass(frozen=True)
class OpenWebsiteIntent:
    site: str


def is_open_default_browser_request(text: str) -> bool:
    normalized = re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE)
    normalized = " ".join(normalized.split())
    normalized = re.sub(r"^(?:кастиэль|кастиль|castiel|капри)\s+", "", normalized)
    normalized = re.sub(r"^пожалуйста\s+|\s+пожалуйста$", "", normalized)
    normalized = re.sub(r"^можешь\s+(?:мне\s+)?", "", normalized)
    return normalized in {
        "открой браузер",
        "открыть браузер",
        "открой мне браузер",
        "открыть мне браузер",
        "открой окно браузера",
        "открыть окно браузера",
        "открой новое окно браузера",
        "открыть новое окно браузера",
        "открой браузер по умолчанию",
        "открыть браузер по умолчанию",
        "запусти браузер",
        "запустить браузер",
    }


_DIRECT_WEB_SEARCH = re.compile(
    r"^(?:найди|найти|поищи|поискать|ищи|загугли|погугли|search(?:\s+for)?|google)"
    r"\s+(?:(?:мне|для меня)\s+)?"
    r"(?:(?:в интернете|в браузере|в гугле|в google|в сети)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)
_BROWSER_SEARCH_FIELD = re.compile(
    r"\b(?:в\s+)?(?:поисков\w*\s+строк\w*|строк\w*\s+поиск\w*|поле\s+поиск\w*)"
    r"\s+(?:напиш\w*|напис\w*|введ\w*|набери\w*|впиш\w*)\s+(?P<query>.+)$",
    re.IGNORECASE,
)
_SEARCH_ACTION_AFTER_BROWSER = re.compile(
    r"\b(?:открой|откройте|запусти|запустите)\s+(?:мне\s+)?браузер\b.*?"
    r"\b(?:найди|поищи|ищи|загугли|погугли|напиш\w*|напис\w*|введ\w*|набери\w*)\s+(?P<query>.+)$",
    re.IGNORECASE,
)
_SEARCH_TRAILING_ACTION = re.compile(
    r"\s+(?:и\s+)?(?:наж\w*|клик\w*|выбери|выполни)\s+"
    r"(?:(?:на\s+)?(?:кнопку|значок)\s+)?(?:поиск|найти|search)\s*[.!?]*$",
    re.IGNORECASE,
)
_LOCAL_SEARCH_TARGET = re.compile(
    r"^(?:файл\w*|папк\w*|каталог\w*|программ\w*|приложени\w*)\b", re.IGNORECASE
)
_OPEN_WEBSITE = re.compile(
    r"^(?:открой(?:те)?|открыть|зайди(?:те)?|зайти|перейди(?:те)?|перейти|посети(?:те)?|посетить)"
    r"\s+(?:(?:мне|пожалуйста)\s+)?(?:сайт|страницу|вебсайт|website|site)\s+(?P<site>.+)$",
    re.IGNORECASE,
)
_OPEN_DOMAIN = re.compile(
    r"^(?:открой(?:те)?|открыть|зайди(?:те)?|перейди(?:те)?|посети(?:те)?)"
    r"\s+(?:(?:мне|пожалуйста)\s+)?(?P<site>(?:https?://)?(?:[\w-]+\.)+[a-zа-я]{2,}(?:/[^\s]*)?)$",
    re.IGNORECASE,
)
_IMAGE_SEARCH = re.compile(
    r"^(?:я\s+)?(?:хочу|хотелось\s+бы|мне\s+нужно|мне\s+нужны|покажи|найди|поищи|открой)"
    r"(?:\s+мне)?\s+(?:(?:найти|посмотреть|увидеть|показать)\s+)?"
    r"(?:картинк\w*|изображени\w*|фотографи\w*|фото)\s+(?P<query>.+)$",
    re.IGNORECASE,
)
_BARE_IMAGE_SEARCH = re.compile(
    r"^(?:картинк\w*|изображени\w*|фотографи\w*|фото)\s+(?P<query>.+)$",
    re.IGNORECASE,
)


def parse_open_website_request(text: str) -> str | None:
    """Extract a website name or URL from an explicit open-site command."""
    value = " ".join(text.strip().split())
    value = re.sub(
        r"^(?:кастиэль|кастиль|castiel|капри)\s*[,.:;-]?\s*", "", value, flags=re.IGNORECASE
    )
    match = _OPEN_WEBSITE.match(value) or _OPEN_DOMAIN.match(value)
    if not match:
        return None
    site = match.group("site").strip().rstrip(" .,;!?")
    site = re.sub(r"\s+пожалуйста$", "", site, flags=re.IGNORECASE)
    return site or None


def parse_image_search_request(text: str) -> str | None:
    """Extract a topic from a request to find images, not generate them."""
    value = " ".join(text.strip().split())
    value = re.sub(
        r"^(?:кастиэль|кастиль|castiel|капри)\s*[,.:;-]?\s*", "", value, flags=re.IGNORECASE
    )
    match = _IMAGE_SEARCH.match(value) or _BARE_IMAGE_SEARCH.match(value)
    if not match:
        return None
    query = match.group("query").strip(" \t\r\n.,;:!?\"'«»")
    query = re.sub(r"^(?:с|со|про|о|об|на тему)\s+", "", query, flags=re.IGNORECASE)
    return query or None


def parse_web_search_request(text: str) -> str | None:
    """Extract an explicit web search query from a direct user command."""
    value = " ".join(text.strip().split())
    value = re.sub(
        r"^(?:кастиэль|кастиль|castiel|капри)\s*[,.:;-]?\s*", "", value, flags=re.IGNORECASE
    )

    match = _DIRECT_WEB_SEARCH.match(value)
    if match:
        query = match.group("query")
    else:
        match = _BROWSER_SEARCH_FIELD.search(value)
        if match and re.search(r"\bбраузер\w*\b", value, re.IGNORECASE):
            query = match.group("query")
        else:
            match = _SEARCH_ACTION_AFTER_BROWSER.search(value)
            if not match:
                return None
            query = match.group("query")

    query = _SEARCH_TRAILING_ACTION.sub("", query).strip(" \t\r\n.,;:!?\"'«»")
    if not query or _LOCAL_SEARCH_TARGET.match(query):
        return None
    return query


def is_open_file_request(text: str) -> bool:
    normalized = re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE)
    normalized = " ".join(normalized.split())
    if re.search(r"\bне\s+(?:открой|открыть|открывай|запусти|запустить)\b", normalized):
        return False
    actions = {
        "открой",
        "откройте",
        "откроешь",
        "открыть",
        "открывай",
        "открывайте",
        "запусти",
        "запустите",
        "запустить",
        "open",
        "launch",
        "run",
    }
    return bool(actions.intersection(normalized.split()))


def parse_intent(
    response: str,
) -> (
    OpenAppIntent
    | OpenLocationIntent
    | OpenFileIntent
    | OpenBrowserIntent
    | WebSearchIntent
    | ImageSearchIntent
    | OpenWebsiteIntent
    | None
):
    """Accept only a complete, exact JSON object with a fixed action schema."""
    candidate = response.strip()
    if not candidate.startswith("{") or not candidate.endswith("}"):
        return None
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    intent_type = payload.get("type")
    if not isinstance(intent_type, str):
        return None

    if intent_type == "open_browser" and set(payload) == {"type"}:
        return OpenBrowserIntent()

    if intent_type in {"web_search", "image_search"}:
        if set(payload) != {"type", "query"} or not isinstance(payload.get("query"), str):
            return None
        query = payload["query"].strip()
        if not query or len(query) > 500:
            return None
        if intent_type == "web_search":
            return WebSearchIntent(query=query)
        return ImageSearchIntent(query=query)

    if intent_type == "open_website":
        if set(payload) != {"type", "site"} or not isinstance(payload.get("site"), str):
            return None
        site = payload["site"].strip()
        if not site or len(site) > 2_048:
            return None
        return OpenWebsiteIntent(site=site)

    if intent_type == "open_file":
        if set(payload) != {"type", "path"} or not isinstance(payload.get("path"), str):
            return None
        path = payload["path"].strip()
        if not path or len(path) > 32_767:
            return None
        return OpenFileIntent(path=path)

    if (
        intent_type not in {"open_app", "open_location"}
        or set(payload) != {"type", "name"}
        or not isinstance(payload.get("name"), str)
    ):
        return None
    name = payload["name"].strip()
    max_length = 260 if intent_type == "open_location" else 100
    if not name or len(name) > max_length:
        return None
    if intent_type == "open_app":
        return OpenAppIntent(name=name)
    return OpenLocationIntent(name=name)
