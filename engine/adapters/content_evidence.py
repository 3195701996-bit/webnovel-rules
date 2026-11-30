"""Project explicit classification labels from an edition into advisory evidence."""
import re
import unicodedata


def content_topics(labels, origin="source"):
    """Keep source spelling and order, and keep each work within the evaluate contract."""
    result = []
    seen = set()
    for value in labels:
        if not isinstance(value, str):
            continue
        label = " ".join(value.split())
        if (not label or len(label) > 80 or label in seen
                or any(unicodedata.category(c) in {"Cc", "Cs"} for c in label)):
            continue
        seen.add(label)
        result.append({"origin": origin, "topic": label})
        if len(result) == 128:
            break
    return result


# Legado "kind" also holds status, chapter counts, or free prose in some sources.
# Accept only a rule targeting classification metadata, before any rewrites/fallbacks.
_LABELED_CLASSIFICATION = {
    '.cat@text##分类：': '.cat@text',
    r'div.cover p!2@text##分类[:：]\s*': 'div.cover p!2@text',
}
_CATEGORY_LINE = re.compile(r'\s*分类[:：]\s*([^\r\n:：]+?)\s*')
_GENRE_TEXT = re.compile(r'(?:[a-z]+)?[.#](?:genre|genres|category|categories|tags?)@(?:text|ownText)')
_OG_CATEGORY = re.compile(r"""(?:meta)?\[property=(['"]?)og:novel:category\1\]@content""")


def labeled_category_topics(values):
    """A generic catalog row is classification evidence only with its explicit field label."""
    return content_topics(match.group(1) for line in values
                          if isinstance(line, str) and (match := _CATEGORY_LINE.fullmatch(line)))


def rule_content_topics(rule, engine, element):
    """Project each explicit category from an existing per-edition rule context."""
    if not isinstance(rule, str):
        return []
    rule = rule.strip()
    if selector := _LABELED_CLASSIFICATION.get(rule):
        # These selectors can return status, counts or prose. Inspect each unstripped field.
        return labeled_category_topics(engine.get_elements(selector, element))
    if _OG_CATEGORY.fullmatch(rule):
        # Quote the namespaced value, including for old source JSON with a bare colon.
        rule = 'meta[property="og:novel:category"]@content'
    elif not _GENRE_TEXT.fullmatch(rule):
        return []
    return content_topics(engine.get_elements(rule, element))
