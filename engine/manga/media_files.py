"""Local media accounting shared by whole-book and chapter-level removal."""
import os
import shutil
import stat


def regular_size(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return 0
    return info.st_size if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 else 0


def directory_size(path):
    if os.path.islink(path):
        raise OSError("漫画目录指向链接")
    def fail(error):
        raise error
    return sum(regular_size(os.path.join(root, name))
               for root, _, names in os.walk(path, onerror=fail) for name in names)


def remove_directory(path):
    """Return removed payload bytes and whether the directory is now gone."""
    try:
        before = directory_size(path)
    except OSError:
        return 0, False
    try:
        shutil.rmtree(path)
    except OSError:
        pass
    if not os.path.lexists(path):
        return before, True
    try:
        after = directory_size(path)
    except OSError:
        return 0, False
    return max(0, before - after), False


def linked_book(root, source, comic_id):
    folder = os.path.join(root, source)
    return os.path.islink(folder) or os.path.islink(os.path.join(folder, comic_id))
