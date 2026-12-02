"""Laundry rooms of the residence, their machines and the programs they offer.

Hard-coded on purpose: the residence has a fixed set of machines.
"""

ROOMS = {
    "basement": {"name": "Basement (Building A)", "washers": 4, "dryers": 3},
    "ground": {"name": "Ground floor (Building B)", "washers": 2, "dryers": 2},
}
DEFAULT_ROOM = "basement"

# (label, minutes)
PROGRAMS = {
    "washer": [("Quick", 30), ("Normal", 45), ("Intensive", 60)],
    "dryer": [("Low heat", 40), ("Normal", 60)],
}


def machines_of(room_id):
    """Return [{"id": "washer-1", "kind": "washer", "name": "Washer #1"}, ...]."""
    room = ROOMS[room_id]
    result = []
    number = 1
    for kind, count in (("washer", room["washers"]), ("dryer", room["dryers"])):
        for _ in range(count):
            result.append(
                {"id": f"{kind}-{number}", "kind": kind, "name": f"{kind.title()} #{number}"}
            )
            number += 1
    return result


def find_machine(room_id, machine_id):
    for machine in machines_of(room_id):
        if machine["id"] == machine_id:
            return machine
    return None


def valid_minutes(kind):
    return {minutes for _, minutes in PROGRAMS[kind]}
