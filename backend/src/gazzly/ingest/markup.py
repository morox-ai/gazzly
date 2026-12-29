from typing import cast

from lxml import etree, html

from gazzly.exceptions import ParseError


def parse_html(markup: str, url: str) -> html.HtmlElement:
    try:
        parser = html.HTMLParser(encoding="utf-8")
        return cast(html.HtmlElement, html.document_fromstring(markup.encode(), parser=parser))
    except (etree.ParserError, ValueError) as err:
        raise ParseError(f"{url} is not a web page") from err


def select_nodes(tree: html.HtmlElement, xpath: str) -> list[html.HtmlElement]:
    return cast(list[html.HtmlElement], tree.xpath(xpath))


def select_strings(tree: html.HtmlElement, xpath: str) -> list[str]:
    return cast(list[str], tree.xpath(xpath))


def remove_nodes(tree: html.HtmlElement, xpath: str) -> None:
    for node in select_nodes(tree, xpath):
        node.drop_tree()


def inner_text(tree: html.HtmlElement) -> str:
    return " ".join(" ".join(str(part) for part in tree.itertext()).split())
