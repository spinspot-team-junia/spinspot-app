"""Usage report: when is the laundry room busy or quiet?

Built from the cycle log (one row per started cycle) of the last 7 days.
The reporter job writes it to Blob Storage every hour; the web app only reads it.
"""

from collections import Counter
from datetime import datetime, timezone

OPEN_HOURS = range(8, 23)  # laundry rooms are open 08:00-23:00
DAYS = 7


def build(cycles, rooms):
    """cycles: [{"room": ..., "hour": 0-23, "minutes": ...}, ...] (local Paris hours)."""
    per_room = {}
    for room_id, room in rooms.items():
        hours = Counter(c["hour"] for c in cycles if c["room"] == room_id)
        counts = [hours.get(h, 0) for h in OPEN_HOURS]
        total = sum(counts)
        quiet = sorted(OPEN_HOURS, key=lambda h: (hours.get(h, 0), h))[:3]
        per_room[room_id] = {
            "name": room["name"],
            "total_cycles": total,
            "hours": [{"hour": h, "cycles": hours.get(h, 0)} for h in OPEN_HOURS],
            "busiest_hour": max(OPEN_HOURS, key=lambda h: (hours.get(h, 0), -h)) if total else None,
            "quiet_hours": sorted(quiet) if total else [],
        }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "days": DAYS,
        "rooms": per_room,
    }
