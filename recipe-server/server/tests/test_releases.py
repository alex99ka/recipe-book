"""The apps' update check goes through the server: cached, and stale beats failing."""
import requests

import api


class _Res:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._body


def test_releases_are_cached_and_survive_githubs_limit(client, monkeypatch):
    calls = []
    answer = [_Res(200, [{"tag_name": "5.23.0"}])]
    monkeypatch.setattr(api.requests, "get", lambda url, **kw: calls.append(url) or answer[0])
    monkeypatch.setattr(api, "_releases", {})

    get = lambda: client.get("/api/v1/releases/recipe-book")  # noqa: E731  (no sign-in)
    assert get().json() == [{"tag_name": "5.23.0"}]
    assert get().json() == [{"tag_name": "5.23.0"}] and len(calls) == 1       # cached
    assert calls[0].endswith("/repos/alex99ka/recipe-book/releases?per_page=10")

    api._releases["recipe-book"] = (0.0, api._releases["recipe-book"][1])   # 10 minutes on
    answer[0] = _Res(403)                                       # GitHub's hourly limit
    assert get().json() == [{"tag_name": "5.23.0"}] and len(calls) == 2       # the last good list
    assert get().status_code == 200 and len(calls) == 2         # and not asked again right away

    assert client.get("/api/v1/releases/todo-shopping").status_code == 502   # nothing cached yet
    assert client.get("/api/v1/releases/todo-shopping").status_code == 502 and len(calls) == 3  # not retried
    assert client.get("/api/v1/releases/other").status_code == 404


def test_the_last_list_survives_a_restart(client, monkeypatch):
    answer = [_Res(200, [{"tag_name": "5.26.0"}])]
    monkeypatch.setattr(api.requests, "get", lambda url, **kw: answer[0])
    monkeypatch.setattr(api, "_releases", {})
    assert client.get("/api/v1/releases/recipe-book").status_code == 200
    monkeypatch.setattr(api, "_releases", {})                   # restarted
    answer[0] = _Res(403)                                       # and GitHub refuses
    assert client.get("/api/v1/releases/recipe-book").json() == [{"tag_name": "5.26.0"}]
