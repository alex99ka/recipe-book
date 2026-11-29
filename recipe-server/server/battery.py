"""Battery state of charge, last-charge detection and a runtime estimate.

The device reports its battery voltage on every wake (roughly every 30 minutes
on the timer, more often while someone is cooking), and that stream is all
there is: the hardware has no "charging" signal. A charge therefore shows up as
the voltage jumping between two consecutive wakes, which discharge never does.

Kept free of the database so the logic can be checked on its own; app.py reads
and writes the state keys these functions take and return.

    docker exec recipe-server python battery.py
"""
from datetime import datetime, timedelta
from typing import Optional

# A rise between two consecutive wakes means the cell was charged in between.
# Near the top the rise is small: plugging in at ~98% went 4120 -> 4200 mV, an
# 80 mV step that a 100 mV threshold missed. So a modest rise counts when it
# lands at the top, where only a charger puts the cell; anywhere else it takes a
# rise no reading wobble produces. Both are calibration knobs.
CHARGE_JUMP_MV = 60
CHARGE_TOP_MV = 4100
CHARGE_JUMP_ANYWHERE_MV = 150

# Don't guess a drain rate from too little: an hour of readings or a 1% drop is
# mostly noise and would predict months or hours at random.
MIN_DAYS = 1.0
MIN_DROP = 3


def battery_percent(mv) -> Optional[int]:
    """Rough state of charge for a single-cell LiPo.

    Voltage maps to charge non-linearly, so this uses a small piecewise curve
    rather than a straight line between 3.3V and 4.2V — a linear reading shows
    ~50% when the cell is closer to 80%, which makes the display look like it is
    dying when it isn't.
    """
    try:
        mv = int(mv)
    except (TypeError, ValueError):
        return None
    curve = [(3300, 0), (3600, 10), (3700, 25), (3750, 40), (3850, 60),
             (3950, 75), (4050, 88), (4150, 97), (4200, 100)]
    if mv <= curve[0][0]:
        return 0
    if mv >= curve[-1][0]:
        return 100
    for (v1, p1), (v2, p2) in zip(curve, curve[1:]):
        if v1 <= mv <= v2:
            return round(p1 + (p2 - p1) * (mv - v1) / (v2 - v1))
    return None


def _int(v) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def update(state: dict, mv: int, now: datetime) -> dict:
    """State changes for a new reading.

    `state` holds last_battery_mv, charged_at, ref_at and ref_pct. ref_* is the
    point the drain rate is measured from: the end of the last charge, or the
    first reading ever if no charge has been seen yet. While the cell is still
    at (or back up to) that level, e.g. left on the charger at 100%, the
    reference moves forward with it, so plugged-in time doesn't count as
    "lasted a long time on battery".
    """
    pct = battery_percent(mv)
    out = {"last_battery_mv": mv, "last_seen_at": now.isoformat()}
    prev = _int(state.get("last_battery_mv"))
    ref_pct = _int(state.get("ref_pct"))
    rise = mv - prev if prev is not None else 0
    charging = (rise >= CHARGE_JUMP_MV and mv >= CHARGE_TOP_MV) or rise >= CHARGE_JUMP_ANYWHERE_MV
    if charging or ref_pct is None or pct >= ref_pct:
        out.update(ref_at=now.isoformat(), ref_pct=pct)
        # Still topped up since the charge: keep "last charged" at the moment
        # it came off the charger, not when it first reached full.
        topped_up = state.get("charged_at") and state.get("charged_at") == state.get("ref_at")
        if charging or topped_up:
            out["charged_at"] = now.isoformat()
    return out


def estimate(state: dict) -> dict:
    """What the settings page shows: charge level, last charge, time left.

    days_left is None while there isn't enough history to measure a drain
    rate; the page says so instead of printing a wild guess.
    """
    pct = battery_percent(state.get("last_battery_mv"))
    seen = _parse(state.get("last_seen_at"))
    ref_at, ref_pct = _parse(state.get("ref_at")), _int(state.get("ref_pct"))
    out = {"pct": pct, "charged_at": _parse(state.get("charged_at")),
           "days_left": None, "empty_at": None, "per_day": None}
    if pct is None or not seen or not ref_at or ref_pct is None:
        return out
    days = (seen - ref_at).total_seconds() / 86400
    drop = ref_pct - pct
    if days < MIN_DAYS or drop < MIN_DROP:
        return out
    # ponytail: linear in percent since the last charge. The percent curve
    # already straightens out the voltage, but a week with heavy cooking skews
    # it until the next charge; a rolling window would fix that if it matters.
    per_day = drop / days
    out.update(per_day=per_day, days_left=pct / per_day,
               empty_at=seen + timedelta(days=pct / per_day))
    return out


def _parse(v) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


if __name__ == "__main__":
    from datetime import timezone
    t0 = datetime(2026, 10, 1, 8, tzinfo=timezone.utc)
    h = lambda n: t0 + timedelta(hours=n)
    s: dict = {}

    def feed(mv, at):
        s.update(update(s, mv, at))

    feed(3850, h(0))                              # first reading: baseline, no charge
    assert s["ref_pct"] == 60 and "charged_at" not in s
    feed(3830, h(1))                              # noise/drain: no charge
    assert "charged_at" not in s and estimate(s)["days_left"] is None
    feed(4000, h(2)); feed(4160, h(2.5))          # on the charger: two rises
    assert s["charged_at"] == h(2.5).isoformat() and s["ref_pct"] == 98
    feed(4200, h(3)); feed(4200, h(5))            # left plugged in at full
    assert s["charged_at"] == h(5).isoformat(), "last charged = when it came off"
    feed(4190, h(6))                              # unplugged, small sag
    assert s["charged_at"] == h(5).isoformat()
    assert estimate(s)["days_left"] is None, "too soon to estimate"
    feed(4050, h(5 + 48))                         # two days later: 100 -> 88
    e = estimate(s)
    assert abs(e["per_day"] - 6) < 0.01 and abs(e["days_left"] - 88 / 6) < 0.01
    feed(4060, h(5 + 49))                         # +10 mV jitter is not a charge
    assert s["charged_at"] == h(5).isoformat()

    # The real readings of 2026-10-04: plugged in at ~98%, an 80 mV step.
    s.clear()
    for i, mv in enumerate([4196, 4142, 4120]):
        feed(mv, h(100 + i))
    assert not s.get("charged_at")
    feed(4200, h(104))
    assert s["charged_at"] == h(104).isoformat(), "top-up from 98% is a charge"
    # A mid-range wobble of the same size is not; a real partial charge is.
    s.clear(); feed(3800, h(200)); feed(3870, h(201))
    assert not s.get("charged_at")
    feed(4050, h(202))
    assert s["charged_at"] == h(202).isoformat()
    print("battery ok")
