"""The idle screen's calendar legend lists only calendars with events on show."""
import render


def test_an_empty_calendar_is_left_out_of_the_legend():
    cals = [{"name": "בית", "shade": 0}, {"name": "עבודה", "shade": 1}, {"name": "ריק", "shade": 2}]
    days = [{"label": "א", "date": 1, "is_today": True, "events": [
        {"title": "x", "cal": 0, "cal_name": "בית"}, {"title": "y", "cal": 1, "cal_name": "עבודה"}]},
        {"label": "ב", "date": 2, "events": []}]
    html = render._env.get_template("idle.html").render(days=days, calendars=cals, weather={})
    assert "בית" in html and "עבודה" in html and "ריק" not in html
