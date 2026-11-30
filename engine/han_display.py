"""OpenCC display vocabulary shared by the browser and chapter search."""
from functools import lru_cache
from importlib import resources

PREFIX = {"s2t": "ST", "t2s": "TS"}


def table_bytes(mode):
    folder = resources.files("opencc").joinpath("dictionary")
    parts = [folder.joinpath(PREFIX[mode] + kind + ".txt").read_bytes().rstrip(b"\r\n")
             for kind in ("Characters", "Phrases")]
    return b"\n".join(parts) + b"\n"


@lru_cache(maxsize=2)
def converter(mode):
    words, lengths = {}, {}
    for row in table_bytes(mode).decode("utf-8").splitlines():
        source, choices = row.split("\t", 1)
        target = choices.partition(" ")[0]
        if source and target and len(source) == len(target):
            words[source] = target
            lengths[source[0]] = max(lengths.get(source[0], 0), len(source))

    def convert(text):
        pieces = []
        at = unchanged = 0
        while at < len(text):
            longest = min(lengths.get(text[at], 0), len(text) - at)
            for size in range(longest, 0, -1):
                key = text[at:at + size]
                value = words.get(key)
                if value is not None:
                    if key != value:
                        pieces.extend((text[unchanged:at], value))
                        unchanged = at + size
                    at += size
                    break
            else:
                at += 1
        if not pieces:
            return text
        pieces.append(text[unchanged:])
        return "".join(pieces)

    return convert
