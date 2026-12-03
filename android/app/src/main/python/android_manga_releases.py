"""Select unread release IDs from the reader's displayed catalog using the embedded engine."""
import json

from server.manga_releases import select


def tracked_ids(catalog, preference):
    rows = select(json.loads(catalog), json.loads(preference))
    return json.dumps([row["id"] for row in rows])
