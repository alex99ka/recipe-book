"""Data for the idle screen: weather now, and calendar events later.

The panel sits in a kitchen and is blank between recipes, so after a period of
inactivity it shows something useful instead. Weather works today; the calendar
half is scaffolded but returns a placeholder until a calendar feed is supplied.
"""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

load_dotenv()

# Defaults to Tel Aviv. Override in .env for a different town.
LATITUDE = float(os.environ.get("WEATHER_LAT", "32.0853"))
LONGITUDE = float(os.environ.get("WEATHER_LON", "34.7818"))
LOCATION_NAME = os.environ.get("WEATHER_PLACE", "תל אביב")
TIMEZONE = os.environ.get("WEATHER_TZ", "Asia/Jerusalem")

# One or more private ICS URLs (Google Calendar → Settings for that calendar →
# "Secret address in iCal format"), separated by commas or newlines.
#
# Plural on purpose: Google's secret address is per-calendar, not per-account,
# so a single URL exports one calendar only. The first one supplied here was a
# shared calendar with 148 events, exactly one of them in the future — the
# screen looked broken when it was merely pointed at the wrong calendar.
#
# This is now only the seed value. Calendars are managed in the web app and
# stored in the database; these are imported once, the first time that list is
# read, so an existing deployment keeps working without anyone re-entering URLs.
CALENDAR_ICS_URL = os.environ.get("CALENDAR_ICS_URL", "")

# How many visually distinct shades the 1-bit panel can actually carry. Measured
# rather than assumed: a strip of candidate chips was rendered through the real
# pipeline (Chromium → Floyd–Steinberg → 1-bit) at the 8px size they appear on
# screen, and black / dark / mid / light grey / outline came out clearly
# separable, while a sixth step did not. Beyond five calendars the shades repeat
# — which the settings page says out loud rather than quietly lying.
MAX_SHADES = 5

# Which of the five shades to actually use, given how many calendars there are.
# With three feeds, taking the first three (black, dark, mid) puts the two
# hardest-to-separate steps next to each other for no reason — the light and
# outline ends are sitting unused. Spreading the choice across the range instead
# means two calendars get black and outline, three get black, mid and outline,
# and only at five do the close pairs appear at all.
_SPREAD = {1: [0], 2: [0, 4], 3: [0, 2, 4], 4: [0, 2, 3, 4], 5: [0, 1, 2, 3, 4]}


def shade_for(index: int, total: int) -> int:
    """The shade a calendar should use, given its position and how many there are."""
    spread = _SPREAD.get(min(total, MAX_SHADES), _SPREAD[MAX_SHADES])
    return spread[index % len(spread)]


def env_calendars() -> list[dict]:
    """Feeds configured the old way, in CALENDAR_ICS_URL. Seed data only."""
    raw = CALENDAR_ICS_URL.replace(chr(10), ",").replace(";", ",")
    urls = [u.strip() for u in raw.split(",") if u.strip().startswith("http")]
    return [{"name": calendar_name(u), "url": u} for u in urls]


def calendar_name(url: str) -> str:
    """A readable name guessed from a Google iCal URL.

    Google's secret address embeds the calendar's id: an email address for a
    primary calendar, or a random hex string @group.calendar.google.com for a
    shared one. The first makes a decent default name; the second does not, so
    it falls back to something neutral the user can rename.
    """
    from urllib.parse import unquote
    for part in unquote(url).split("/"):
        if "@" in part:
            local = part.split("@")[0]
            if part.endswith("group.calendar.google.com"):
                return "יומן משותף"
            return local
    return "יומן"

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


def get_events(days_ahead: int = 21, limit: int = 12, calendars=None) -> list[dict]:
    """Upcoming calendar events from every configured feed, recurrences expanded.

    Each event carries the index of the calendar it came from, which the idle
    screen turns into a shade of grey so a glance tells you whose event it is.

    Returns [] when no calendar is configured, so the idle screen can be built
    and tested without one attached.
    """
    cals = env_calendars() if calendars is None else calendars
    if not cals:
        return []
    merged = []
    for i, cal in enumerate(cals):
        try:
            resp = requests.get(cal["url"], timeout=25)
            resp.raise_for_status()
            for e in parse_ics(resp.content, days_ahead=days_ahead, limit=limit):
                merged.append(e | {"cal": i % MAX_SHADES, "cal_name": cal.get("name", "")})
        except Exception:
            # One unreachable calendar must not blank the others, and a failure
            # here must never take the idle screen down.
            continue
    # Merging can surface the same event twice when calendars are shared between
    # accounts; drop exact repeats, keeping the copy from the earlier calendar.
    seen, out = set(), []
    for e in sorted(merged, key=lambda x: (x.get("date_iso") or "", x.get("time") or "",
                                           x.get("cal", 0))):
        key = (e.get("date_iso"), e.get("time"), e.get("title"))
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out[:limit]


def parse_ics(data, days_ahead: int = 21, limit: int = 12) -> list[dict]:
    """Expand an ICS feed into the next few events.

    Uses icalendar + recurring_ical_events rather than reading the file by hand.
    A real feed folds long lines (a title continues on the next line, prefixed
    with a space), carries per-event timezones (DTSTART;TZID=Asia/Jerusalem),
    mixes timed and all-day events, and repeats events via RRULE. A hand-rolled
    reader silently truncated titles and dropped every recurring event, because
    recurrences only carry their original start date — which is usually in the
    past.
    """
    import icalendar
    import recurring_ical_events

    tz = ZoneInfo(TIMEZONE)
    cal = icalendar.Calendar.from_ical(data)
    now = datetime.now(tz)
    window_end = now + timedelta(days=days_ahead)
    occurrences = recurring_ical_events.of(cal).between(now, window_end)

    events = []
    for ev in occurrences:
        start = ev.get("DTSTART").dt
        all_day = not isinstance(start, datetime)
        if all_day:
            start_dt = datetime.combine(start, datetime.min.time(), tzinfo=tz)
        else:
            start_dt = start.astimezone(tz) if start.tzinfo else start.replace(tzinfo=tz)
        if start_dt < now and not all_day:
            continue
        events.append({
            "start": start_dt,
            "title": str(ev.get("SUMMARY", "")).strip(),
            "time": "" if all_day else start_dt.strftime("%H:%M"),
            "day": _day_label(start_dt, now),
        })

    events.sort(key=lambda e: e["start"])
    seen, out = set(), []
    for e in events:
        if not e["title"]:
            continue
        key = (e["title"], e["start"])
        if key in seen:
            continue
        seen.add(key)
        out.append({k: e[k] for k in ("title", "time", "day")}
                   | {"date": e["start"].strftime("%d/%m"),
                      "date_iso": e["start"].date().isoformat()})
        if len(out) >= limit:
            break
    return out


def count_upcoming(url: str, days_ahead: int = 30) -> int:
    """How many events a single feed actually has coming up.

    Shown next to each calendar in the settings page. The one bug this whole
    feature grew out of was a feed that was reachable, valid, and full of
    events — 148 of them, all but one in the past. "Connected" told nobody
    anything; "0 events in the next 30 days" would have.
    """
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    return len(parse_ics(resp.content, days_ahead=days_ahead, limit=500))


def get_days(days: int = 4, per_day: int = 5, events=None, calendars=None) -> list[dict]:
    """Events bucketed into consecutive day columns, Google-Calendar style.

    Empty days are included deliberately: a column per day keeps the grid
    aligned and makes "nothing on Friday" readable at a glance, which a list
    grouped only by days-that-have-events cannot do.
    """
    tz = ZoneInfo(TIMEZONE)
    today = datetime.now(tz).date()
    evs = (get_events(days_ahead=days + 1, limit=200, calendars=calendars)
           if events is None else events)

    buckets = {}
    for e in evs:
        buckets.setdefault(e.get("date_iso"), []).append(e)

    out = []
    for i in range(days):
        d = today + timedelta(days=i)
        key = d.isoformat()
        items = sorted(buckets.get(key, []), key=lambda e: e.get("time") or "")
        out.append({
            "label": "היום" if i == 0 else ("מחר" if i == 1 else _DAYS[d.weekday()]),
            "date": d.strftime("%d/%m"),
            "is_today": i == 0,
            "events": items[:per_day],
            "more": max(0, len(items) - per_day),
        })
    return out


def _day_label(when: datetime, now: datetime) -> str:
    """'היום' / 'מחר' read better than a weekday name for imminent events."""
    delta = (when.date() - now.date()).days
    if delta == 0:
        return "היום"
    if delta == 1:
        return "מחר"
    return _DAYS[when.weekday()]
