"""Demo data so the app runs without an API key. Shapes mirror our own API output."""
import math
import random
from datetime import date, timedelta

LEAGUES = [
    {"code": "PL", "name": "Premier League", "country": "England"},
    {"code": "PD", "name": "La Liga", "country": "Spain"},
    {"code": "SA", "name": "Serie A", "country": "Italy"},
]

_TEAMS = {
    "PL": ["Arsenal", "Man City", "Liverpool", "Chelsea", "Tottenham", "Newcastle"],
    "PD": ["Real Madrid", "Barcelona", "Atletico", "Sevilla", "Valencia", "Villarreal"],
    "SA": ["Inter", "Juventus", "AC Milan", "Napoli", "Roma", "Lazio"],
}

_LINEUP_POSITIONS = (
    ["Goalkeeper"] + ["Defence"] * 4 + ["Midfield"] * 3 + ["Offence"] * 3
)
_SQUAD_POSITIONS = (
    ["Goalkeeper"] * 2 + ["Defence"] * 6 + ["Midfield"] * 6 + ["Offence"] * 4
)


def _team_id(code: str, i: int) -> str:
    return f"{code}{i}"


def _parse_team_id(team_id: str) -> tuple[str, int] | None:
    code, idx = team_id[:2], team_id[2:]
    if code not in _TEAMS or not idx.isdigit():
        return None
    i = int(idx)
    if i >= len(_TEAMS[code]):
        return None
    return code, i


def standings(code: str) -> list[dict]:
    teams = _TEAMS.get(code, [])
    rows = []
    for i, name in enumerate(teams):
        played = 16
        won = 12 - i
        drawn = 2 + (i % 3)
        lost = played - won - drawn
        gf = 34 - i * 3
        ga = 10 + i * 3
        rows.append(
            {
                "position": i + 1,
                "team_id": _team_id(code, i),
                "team": name,
                "played": played,
                "won": won,
                "drawn": drawn,
                "lost": lost,
                "goals_for": gf,
                "goals_against": ga,
                "goal_diff": gf - ga,
                "points": won * 3 + drawn,
            }
        )
    return rows


def matches(code: str, day: str) -> list[dict]:
    teams = _TEAMS.get(code, [])
    out = []
    for i in range(0, len(teams) - 1, 2):
        mid = f"{code}-{day}-{i // 2}"
        finished = day < date.today().isoformat()
        out.append(
            {
                "id": mid,
                "league": code,
                "date": day,
                "time": f"{15 + i // 2}:00",
                "status": "FINISHED" if finished else "SCHEDULED",
                "home_id": _team_id(code, i),
                "away_id": _team_id(code, i + 1),
                "home": teams[i],
                "away": teams[i + 1],
                "home_score": (i + 2) % 4 if finished else None,
                "away_score": (i + 1) % 3 if finished else None,
            }
        )
    return out


def _lineup(team: str) -> dict:
    starting = [
        {"name": f"{team} Player {n}", "position": _LINEUP_POSITIONS[n - 1], "number": n}
        for n in range(1, 12)
    ]
    bench = [
        {"name": f"{team} Sub {n}", "position": "Substitute", "number": 11 + n}
        for n in range(1, 6)
    ]
    return {"formation": "4-3-3", "starting": starting, "bench": bench}


def match_detail(match_id: str) -> dict | None:
    try:
        code, rest = match_id.split("-", 1)
        day = rest.rsplit("-", 1)[0]
    except ValueError:
        return None
    for m in matches(code, day):
        if m["id"] == match_id:
            detail = dict(m)
            finished = m["status"] == "FINISHED"
            detail["events"] = (
                [
                    {"minute": 23, "type": "GOAL", "team": m["home"], "player": "Player A"},
                    {"minute": 58, "type": "YELLOW_CARD", "team": m["away"], "player": "Player B"},
                    {"minute": 77, "type": "GOAL", "team": m["away"], "player": "Player C"},
                ]
                if finished
                else []
            )
            # Lineups only exist once a match is played (or about to start)
            detail["lineups"] = {
                "home": _lineup(m["home"]) if finished else None,
                "away": _lineup(m["away"]) if finished else None,
            }
            return detail
    return None


def team_detail(team_id: str) -> dict | None:
    parsed = _parse_team_id(team_id)
    if not parsed:
        return None
    code, i = parsed
    name = _TEAMS[code][i]
    league = next(l["name"] for l in LEAGUES if l["code"] == code)

    today = date.today()
    recent: list[dict] = []
    upcoming: list[dict] = []
    for back in range(1, 6):
        day = (today - timedelta(days=back)).isoformat()
        recent += [m for m in matches(code, day) if team_id in (m["home_id"], m["away_id"])]
    for ahead in range(0, 5):
        day = (today + timedelta(days=ahead)).isoformat()
        upcoming += [m for m in matches(code, day) if team_id in (m["home_id"], m["away_id"])]

    squad = [
        {"name": f"{name} Player {n + 1}", "position": pos, "nationality": "Demo"}
        for n, pos in enumerate(_SQUAD_POSITIONS)
    ]
    return {
        "id": team_id,
        "name": name,
        "league": league,
        "venue": f"{name} Stadium",
        "founded": 1880 + i * 7,
        "coach": "Demo Coach",
        "squad": squad,
        "recent": recent,  # most recent first
        "upcoming": upcoming,
    }


def _poisson(rng: random.Random, lam: float) -> int:
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def finished_matches(code: str) -> list[dict]:
    """Synthetic past season used to train the model in demo mode.

    Teams earlier in the list are stronger. Goals are random but seeded,
    so the data is identical on every run.
    """
    if code == "CL":
        return _cl_finished_matches()
    teams = _TEAMS.get(code, [])
    if not teams:
        return []
    rng = random.Random(f"kickoff-{code}")
    n = len(teams)
    attack = [1.45 - 0.13 * i for i in range(n)]
    defence = [0.70 + 0.10 * i for i in range(n)]

    fixtures: list[tuple[int, int]] = []
    for _ in range(8):  # 8 double round-robins
        pairs = [(h, a) for h in range(n) for a in range(n) if h != a]
        rng.shuffle(pairs)
        fixtures += pairs

    today = date.today()
    matchdays = len(fixtures) // 3
    out = []
    for idx, (h, a) in enumerate(fixtures):
        day = today - timedelta(days=(matchdays - idx // 3) * 3)
        lam_h = 1.15 * 1.3 * attack[h] * defence[a]
        lam_a = 1.15 * attack[a] * defence[h]
        out.append(
            {
                "id": f"{code}-hist-{idx}",
                "league": code,
                "date": day.isoformat(),
                "time": "15:00",
                "status": "FINISHED",
                "home_id": _team_id(code, h),
                "away_id": _team_id(code, a),
                "home": teams[h],
                "away": teams[a],
                "home_score": _poisson(rng, lam_h),
                "away_score": _poisson(rng, lam_a),
            }
        )
    return out


def _cl_finished_matches() -> list[dict]:
    """Synthetic Champions League: clubs from different leagues play each other.

    These games are what connect the leagues, so one model can compare them.
    """
    rng = random.Random("kickoff-CL")
    clubs = [
        (code, i, name)
        for code, names in _TEAMS.items()
        for i, name in enumerate(names)
    ]
    today = date.today()
    out = []
    idx = 0
    while len(out) < 90:
        h, a = rng.sample(clubs, 2)
        if h[0] == a[0]:  # only cross-league pairings
            continue
        att = lambda c: 1.45 - 0.13 * c[1]
        dfn = lambda c: 0.70 + 0.10 * c[1]
        lam_h = 1.15 * 1.3 * att(h) * dfn(a)
        lam_a = 1.15 * att(a) * dfn(h)
        day = today - timedelta(days=(90 - len(out)) * 2 + 1)
        out.append(
            {
                "id": f"CL-hist-{idx}",
                "league": "CL",
                "date": day.isoformat(),
                "time": "20:00",
                "status": "FINISHED",
                "home_id": _team_id(h[0], h[1]),
                "away_id": _team_id(a[0], a[1]),
                "home": h[2],
                "away": a[2],
                "home_score": _poisson(rng, lam_h),
                "away_score": _poisson(rng, lam_a),
            }
        )
        idx += 1
    return out