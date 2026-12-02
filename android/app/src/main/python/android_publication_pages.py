"""Return only the publisher's page labels matching the actual open chapter."""
import json

from android_local_edition import directory_in, load
from engine.publication_navigation import for_book
from engine.txt_catalog import catalog_change


def pages(root, key, url, revision, index):
    directory = directory_in(root, key)
    with catalog_change(directory):
        navigation = for_book(directory, load(directory))
    return json.dumps([[p["paragraph"], p["label"]] for p in navigation["pages"]
                       if p["url"] == url and p["revision"] == revision and p["index"] == index],
                      ensure_ascii=False)
