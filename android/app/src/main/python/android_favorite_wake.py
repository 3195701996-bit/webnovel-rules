"""Wake the Android host after the shared schedule transaction has committed."""
from flask import request, request_finished

_observer = None


def _saved(sender, response, **kwargs):
    if (request.method == "POST" and request.path == "/api/manga/favorites/check-schedule"
            and response.status_code == 200):
        try:
            _observer.saved(response.get_data(as_text=True))
        except Exception:
            sender.logger.exception("Android 计划唤醒登记失败")


def install(observer):
    global _observer
    _observer = observer
    request_finished.connect(_saved, weak=False)
