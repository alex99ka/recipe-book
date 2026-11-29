import alerts


def test_one_message_per_outage(monkeypatch):
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(alerts, "_send", lambda token, chat, text: sent.append(text))
    monkeypatch.setattr(alerts.threading, "Thread",
                        lambda target, args, daemon: type("T", (), {"start": lambda self: target(*args)})())
    job = alerts.route("GET", "/api/v1/recipes/abc-123/comments")
    assert job == "GET /api/v1/recipes/…/comments"
    alerts.failed(job, RuntimeError("boom"))
    alerts.failed(job, RuntimeError("boom again"))   # still failing: quiet
    alerts.ok(job)
    alerts.failed(job, RuntimeError("back"))          # failing anew: tell again
    assert len(sent) == 2 and "boom" in sent[0] and "back" in sent[1]
