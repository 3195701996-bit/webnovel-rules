"""Edition classification labels shared by local imports and source adapters."""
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
