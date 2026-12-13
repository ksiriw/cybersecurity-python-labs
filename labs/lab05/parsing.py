from bs4 import BeautifulSoup, Tag

CONTAINER_SELECTOR = "main#measurements"
CARD_SELECTOR = "article.measurement"


class PageStructureError(ValueError):
    """На сторінці немає очікуваного контейнера або карток."""


def _text(card: Tag, selector: str) -> str:
    """Повернути текст елемента картки або порожній рядок, якщо його немає."""
    element = card.select_one(selector)
    return "" if element is None else element.get_text(" ", strip=True)


def _attribute(element: Tag | None, name: str) -> str:
    """Повернути атрибут елемента або порожній рядок, якщо його немає."""
    return "" if element is None else str(element.get(name, "")).strip()


def parse_page(html: str, source_file: str) -> list[dict]:
    """Виділити первинні записи з HTML-тексту однієї сторінки.

    Картки шукаються лише всередині контейнера, а поля — лише всередині своєї
    картки. Значення x і y залишаються рядками, як на сторінці.
    """
    soup = BeautifulSoup(html, "html.parser")

    container = soup.select_one(CONTAINER_SELECTOR)
    if container is None:
        raise PageStructureError(f"немає контейнера {CONTAINER_SELECTOR}")

    cards = container.select(CARD_SELECTOR)
    if not cards:
        raise PageStructureError(f"у контейнері немає карток {CARD_SELECTOR}")

    return [
        {
            "source_file": source_file,
            "card_index": card_index,
            "record_id": _attribute(card, "data-id"),
            "observed_at": _attribute(card.select_one("time"), "datetime"),
            "group": _text(card, ".group"),
            "x": _text(card, ".x"),
            "y": _text(card, ".y"),
        }
        for card_index, card in enumerate(cards, start=1)
    ]
