"""Keep an EPUB's typography and block layout without loading outside resources."""
import re

import tinycss2

PROPERTIES = {
    "color", "background-color", "font", "font-family", "font-size", "font-style", "font-weight", "font-variant",
    "line-height", "letter-spacing", "word-spacing", "text-align", "text-indent", "text-transform",
    "text-decoration", "text-decoration-color", "text-decoration-style", "text-emphasis",
    "vertical-align", "white-space", "word-break", "overflow-wrap", "hyphens", "direction", "writing-mode",
    "text-orientation", "ruby-position", "ruby-align", "border", "border-collapse", "border-spacing",
    "border-color", "border-style", "border-width", "border-radius", "table-layout", "caption-side",
    "list-style-type", "list-style-position", "width", "height", "max-width", "max-height", "min-width",
    "margin", "padding", "float", "clear", "display", "break-before", "break-after", "break-inside",
    "page-break-before", "page-break-after", "page-break-inside", "orphans", "widows",
}
for side in ("top", "right", "bottom", "left", "inline-start", "inline-end", "block-start", "block-end"):
    for prefix in ("margin", "padding", "border"):
        PROPERTIES.add(prefix + "-" + side)
_SELECTOR = re.compile(r"[\w\s.#,:>+~*()-]{1,768}")
_MEDIA_FEATURE = (r"\(\s*(?:(?:min-|max-)?(?:width|height)\s*:\s*\d+(?:\.\d+)?(?:px|em|rem)"
                  r"|orientation\s*:\s*(?:portrait|landscape)|prefers-color-scheme\s*:\s*(?:light|dark))\s*\)")
_MEDIA = re.compile(r"(?:only\s+)?(?:screen|all)(?:\s+and\s+" + _MEDIA_FEATURE + r")*|"
                    + _MEDIA_FEATURE + r"(?:\s+and\s+" + _MEDIA_FEATURE + r")*", re.IGNORECASE)
_VALUE_TOKENS = {"number", "dimension", "percentage", "ident", "hash", "string", "whitespace"}


def _value(tokens):
    for t in tokens:
        if t.type in _VALUE_TOKENS or (t.type == "literal" and t.value in ",/+-*"):
            continue
        if (t.type == "function" and t.lower_name in ("rgb", "rgba", "hsl", "hsla", "calc", "min", "max", "clamp")
                and _value(t.arguments)):
            continue
        return ""
    value = tinycss2.serialize(tokens).strip()
    return value if value and len(value) <= 512 and not re.search(r"[<>{};\\]", value) else ""


def declarations(source):
    found = []
    for rule in tinycss2.parse_blocks_contents(source, skip_comments=True, skip_whitespace=True):
        if rule.type != "declaration" or rule.lower_name not in PROPERTIES:
            continue
        value = _value(rule.value)
        if value:
            found.append(rule.lower_name + ":" + value + (" !important" if rule.important else ""))
    return ";".join(found)


def _rules(rules, anchor_id, depth=0):
    result = []
    for rule in rules:
        if rule.type == "at-rule" and rule.lower_at_keyword == "media" and rule.content and depth < 4:
            media = tinycss2.serialize(rule.prelude).strip()
            if len(media) <= 256 and all(_MEDIA.fullmatch(part.strip()) for part in media.split(",")):
                nested = tinycss2.parse_rule_list(rule.content, skip_comments=True, skip_whitespace=True)
                inner = _rules(nested, anchor_id, depth + 1)
                if inner:
                    result.append("@media " + media + "{" + inner + "}")
            continue
        if rule.type != "qualified-rule":
            continue
        selector = tinycss2.serialize(rule.prelude).strip()
        if not _SELECTOR.fullmatch(selector):
            continue
        selector = re.sub(r"#([\w-]+)", lambda m: "#" + anchor_id(m[1]), selector)
        selector = re.sub(r"(?<![\w.#:-])html(?:\s*>\s*|\s+)body(?![\w-])", ".epub-body", selector, flags=re.IGNORECASE)
        selector = re.sub(r":root\b", ".epub-body", selector, flags=re.IGNORECASE)
        selector = re.sub(r"(?<![\w.#:-])(?:html|body)(?![\w-])", ".epub-body", selector, flags=re.IGNORECASE)
        style = declarations(rule.content)
        if style:
            result.append(selector + "{" + style + "}")
    return "\n".join(result)


def stylesheet(source, anchor_id):
    if isinstance(source, bytes):
        rules, _ = tinycss2.parse_stylesheet_bytes(source, skip_comments=True, skip_whitespace=True)
    else:
        rules = tinycss2.parse_stylesheet(source, skip_comments=True, skip_whitespace=True)
    return _rules(rules, anchor_id)
