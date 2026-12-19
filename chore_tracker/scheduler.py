import math
from datetime import date, timedelta
from .config import AppConfig, Room


def get_day_index(start_date: date, today: date) -> int:
    return (today - start_date).days


def get_assignment(day_index: int, rooms: list[str], people: list[str]) -> dict[str, str]:
    """
    Assign one room per person per day using a round-robin rotation.

    Every (n_rooms // n_people) days all rooms are covered once (half cycle).
    Over the full cycle (n_rooms days) each person cleans every room exactly once.
    Requires len(rooms) % len(people) == 0.
    """
    n_rooms = len(rooms)
    n_people = len(people)
    if n_rooms == 0 or n_people == 0:
        return {}

    half_cycle = n_rooms // n_people
    if half_cycle == 0:
        # More people than rooms — wrap and advance by day so rooms rotate fairly
        return {person: rooms[(day_index + i) % n_rooms] for i, person in enumerate(people)}

    if n_rooms % n_people == 0:
        day_in_cycle = day_index % n_rooms
        section = day_in_cycle // half_cycle   # rotation phase (0..n_people-1)
        group = day_in_cycle % half_cycle      # room group within the phase
        return {
            person: rooms[group * n_people + (p + section) % n_people]
            for p, person in enumerate(people)
        }

    # Generalized round-robin for non-divisible (n_rooms, n_people):
    # Advance the n_people-wide window by n_people each day so every room is
    # visited without dropping tail rooms or repeating days back-to-back.
    # Shift member offsets once per window lap (n_rooms // gcd days) so every
    # person cleans every room equally even when gcd(n_rooms, n_people) > 1.
    cycle_rooms = n_rooms // math.gcd(n_rooms, n_people)
    base = day_index * n_people
    section = (day_index // cycle_rooms) % n_people
    return {
        person: rooms[(base + (p + section) % n_people) % n_rooms]
        for p, person in enumerate(people)
    }


def get_full_clean(day_index: int, rooms: list[Room], people: list[str]) -> dict[str, list[str]]:
    """
    Split every room between all people (catch-up "full house clean").

    Greedy: biggest rooms (by task count) first, each to the person with the
    fewest tasks so far, ties -> fewest rooms, then member order rotated by day.
    Every room lands exactly once; lists are in config room order.
    """
    if not rooms or not people:
        return {}

    shift = day_index % len(people)
    order = people[shift:] + people[:shift]
    tasks = {p: 0 for p in people}
    count = {p: 0 for p in people}
    got: dict[str, set[str]] = {p: set() for p in people}

    for room in sorted(rooms, key=lambda r: -len(r.tasks)):
        who = min(order, key=lambda p: (tasks[p], count[p], order.index(p)))
        got[who].add(room.name)
        tasks[who] += len(room.tasks)
        count[who] += 1

    return {p: [r.name for r in rooms if r.name in got[p]] for p in people}


def resolve_full_clean(
    saved: dict[str, list[str]], rooms: list[Room], people: list[str]
) -> dict[str, list[str]]:
    """
    Reconcile a saved split with the current config: drop gone members/rooms,
    add new members (empty) and hand unassigned rooms to the lightest person.
    Rooms already assigned never move.
    """
    if not rooms or not people:
        return {}

    by_name = {r.name: r for r in rooms}
    got: dict[str, set[str]] = {
        p: {n for n in saved.get(p, []) if n in by_name} for p in people
    }
    assigned = set().union(*got.values())
    tasks = {p: sum(len(by_name[n].tasks) for n in got[p]) for p in people}

    for room in rooms:
        if room.name in assigned:
            continue
        who = min(people, key=lambda p: (tasks[p], people.index(p)))
        got[who].add(room.name)
        tasks[who] += len(room.tasks)

    return {p: [r.name for r in rooms if r.name in got[p]] for p in people}


def get_schedule(config: AppConfig, days: int = 14) -> list[dict]:
    room_names = [r.name for r in config.rooms]
    member_names = [m.name for m in config.members]
    today = config.today
    schedule = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        idx = get_day_index(config.start_date, day)
        assignments = get_assignment(idx, room_names, member_names)
        schedule.append({"date": day, "day_index": idx, "assignments": assignments})
    return schedule


def todays_rooms(config: AppConfig) -> dict[str, list[str]]:
    """Rooms per member for today: full clean if active, else one-day swap if active, else rotation."""
    members = [m.name for m in config.members]
    room_names = [r.name for r in config.rooms]
    if config.full_clean_active:
        return resolve_full_clean(config.full_clean.assignments, config.rooms, members)
    idx = get_day_index(config.start_date, config.today)
    assignments = get_assignment(idx, room_names, members)
    if config.swap_active:
        valid_rooms = set(room_names)
        for member in members:
            overridden = config.swap.assignments.get(member)
            if overridden and overridden in valid_rooms:
                assignments[member] = overridden
    return {m: [room] for m, room in assignments.items()}
