"""Data for the idle screen: weather now, and calendar events later.

The panel sits in a kitchen and is blank between recipes, so after a period of
inactivity it shows something useful instead. Weather works today; the calendar
half is scaffolded but returns a placeholder until a calendar feed is supplied.
"""
import os
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

load_dotenv()

# Defaults to Tel Aviv. Override in .env for a different town.
LATITUDE = float(os.environ.get("WEATHER_LAT", "32.0853"))
LONGITUDE = float(os.environ.get("WEATHER_LON", "34.7818"))
LOCATION_NAME = os.environ.get("WEATHER_PLACE", "תל אביב")
TIMEZONE = os.environ.get("WEATHER_TZ", "Asia/Jerusalem")

# A private ICS URL (Google Calendar → Settings → "Secret address in iCal
# format"). Unset until provided; the idle screen shows a placeholder instead.
CALENDAR_ICS_URL = os.environ.get("CALENDAR_ICS_URL", "")

# Open-Meteo needs no API key and no account, which matters for a device that
# should keep working for years without someone renewing a credential.
_API = "https://api.open-meteo.com/v1/forecast"

# WMO weather codes -> short Hebrew description and an icon name. Icons are
# drawn as SVG in the template rather than using emoji: emoji come from a colour
# font, and dithering those to 1-bit on the e-ink panel turns them into grey
# mush. Flat black shapes stay crisp.
_CODES = {
    0: ("בהיר", "sun"), 1: ("בהיר בעיקר", "sun"), 2: ("מעונן חלקית", "partly"),
    3: ("מעונן", "cloud"), 45: ("ערפל", "fog"), 48: ("ערפל", "fog"),
    51: ("טפטוף קל", "rain"), 53: ("טפטוף", "rain"), 55: ("טפטוף חזק", "rain"),
    61: ("גשם קל", "rain"), 63: ("גשם", "rain"), 65: ("גשם חזק", "rain"),
    71: ("שלג קל", "snow"), 73: ("שלג", "snow"), 75: ("שלג כבד", "snow"),
    80: ("ממטרים", "rain"), 81: ("ממטרים", "rain"), 82: ("ממטרים עזים", "rain"),
    95: ("סופת רעמים", "storm"), 96: ("סופת רעמים", "storm"), 99: ("סופת רעמים", "storm"),
}

_DAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]


def describe(code) -> tuple[str, str]:
    return _CODES.get(code, ("—", "cloud"))


def get_weather() -> dict:
    """Current conditions plus a three-day outlook. Raises on network failure;
    the caller decides whether a missing forecast is worth failing a render."""
    resp = requests.get(_API, params={
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "current": "temperature_2m,relative_humidity_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "timezone": TIMEZONE,
        "forecast_days": 4,
    }, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    cur = data.get("current", {})
    text, icon = describe(cur.get("weather_code"))
    daily = data.get("daily", {})
    days = []
    # Skip index 0: that is today, already covered by the current conditions.
    for i in range(1, min(4, len(daily.get("time", [])))):
        d_text, d_icon = describe(daily["weather_code"][i])
        date = datetime.fromisoformat(daily["time"][i])
        days.append({
            "label": _DAYS[date.weekday()],
            "icon": d_icon,
            "text": d_text,
            "high": round(daily["temperature_2m_max"][i]),
            "low": round(daily["temperature_2m_min"][i]),
        })

    return {
        "place": LOCATION_NAME,
        "temp": round(cur.get("temperature_2m", 0)),
        "humidity": cur.get("relative_humidity_2m"),
        "text": text,
        "icon": icon,
        "days": days,
    }


def get_events() -> list[dict]:
    """Upcoming calendar events.

    Returns [] until CALENDAR_ICS_URL is configured. Kept as a seam so the idle
    screen's layout and the device-side plumbing can be built and tested now,
    with only this function to fill in later.
    """
    if not CALENDAR_ICS_URL:
        return []
    try:
        resp = requests.get(CALENDAR_ICS_URL, timeout=20)
        resp.raise_for_status()
        return _parse_ics(resp.text)
    except requests.RequestException:
        return []


def _parse_ics(text: str) -> list[dict]:
    """Minimal ICS reader: upcoming timed events, soonest first.

    Deliberately not a full ICS implementation — no recurrence expansion, no
    timezone database. Enough to list what is coming up; worth replacing with a
    real library if recurring events matter.
    """
    events, current = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            if current.get("start") and current.get("title"):
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            key, _, value = line.partition(":")
            key = key.split(";")[0].upper()
            if key == "SUMMARY":
                current["title"] = value
            elif key == "DTSTART":
                try:
                    v = value.rstrip("Z")
                    fmt = "%Y%m%dT%H%M%S" if "T" in v else "%Y%m%d"
                    dt = datetime.strptime(v, fmt)
                    current["start"] = dt.replace(tzinfo=timezone.utc)
                    current["time"] = dt.strftime("%H:%M") if "T" in v else ""
                except ValueError:
                    pass

    now = datetime.now(timezone.utc)
    upcoming = [e for e in events if e["start"] >= now]
    upcoming.sort(key=lambda e: e["start"])
    return [{"title": e["title"], "time": e.get("time", ""),
             "day": _DAYS[e["start"].weekday()]} for e in upcoming[:6]]
