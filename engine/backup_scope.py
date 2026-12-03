"""Portable configuration backup namespace shared by the desktop and native restore review."""
import re

MIB = 1024 * 1024
TOTAL = 64 * MIB
FIXED = {
    "book_progress.json": "小说进度", "novel_bookmarks.json": "小说书签",
    "novel_cleaning_exceptions.json": "清洗例外", "personal_shelves.json": "书架分组与稍后读",
    "saved_searches.json": "已保存的搜索", "source_groups.json": "来源分组",
    "reading_status.json": "阅读状态", "manga/_bookmarks.json": "漫画书签",
    "manga/_library.json": "漫画书库", "manga/_history.json": "漫画进度",
    "manga/_favorites.json": "漫画收藏", "manga/_release_preferences.json": "漫画译本偏好",
}
FOLDERS = {"sources": "书源配置", "manga/_subscriptions": "逐章追更",
           "manga/_personal_metadata": "漫画个人资料与自选封面", "novel_annotations": "小说划线与批注"}
EXCLUDED = "不含小说正文、目录、书名作者修复、原始 TXT、漫画章节图片、缓存、日志和回收站。"
HEX = re.compile(r"[a-f0-9]{64}\.json")


def category(name):
    if name in FIXED:
        return FIXED[name]
    folder, _, leaf = name.rpartition("/")
    if folder == "sources" and re.fullmatch(r"[^/\\:\x00-\x1f]+\.json", leaf) and ".." not in leaf:
        return FOLDERS[folder]
    if folder in FOLDERS and HEX.fullmatch(leaf):
        return FOLDERS[folder]
    raise ValueError("备份文件名不在允许范围内")


def target(data, sources, name):
    category(name)
    base, rel = (sources, name[8:]) if name.startswith("sources/") else (data, name)
    path = base / rel
    if base.is_symlink() or path.resolve() != base.resolve() / rel:
        raise ValueError("备份文件路径指向其他位置")
    return path


def limit(name):
    if name == "manifest.json":
        return 2 * MIB
    return (6 if name.startswith("manga/_personal_metadata/") else 16) * MIB


def names_on_disk(data, sources):
    names = list(FIXED)
    for folder in ("sources", "manga/_subscriptions", "manga/_personal_metadata"):
        directory = sources if folder == "sources" else data / folder
        if directory.is_symlink():
            raise ValueError("备份目录指向其他位置")
        if directory.exists():
            for entry in sorted(directory.iterdir()):
                if (entry.name.endswith(".json") if folder == "sources" else HEX.fullmatch(entry.name)):
                    names.append(folder + "/" + entry.name)
    return names
