"""Match outcome model: Poisson attack/defence strengths with time decay.

Each team gets an ATTACK rating (1.0 = league average, higher = scores more)
and a DEFENCE rating (1.0 = average, LOWER = concedes less). Expected goals:

    home_goals ~ Poisson(mu * home_adv * attack[home] * defence[away])
    away_goals ~ Poisson(mu * attack[away] * defence[home])

Ratings are fitted on past results by iterative proportional fitting (the
maximum-likelihood solution of a Poisson model), with:
  - time decay: recent matches count more (half-life HALF_LIFE_DAYS)
  - shrinkage: teams with few matches are pulled towards average
Pure Python, no extra dependencies.

Known simplifications (good "future work" for a README):
  - goals are treated as independent (slightly under-predicts draws)
  - only the current season is used (more history would help)
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

HALF_LIFE_DAYS = 120
SHRINK = 4.0  # pseudo-matches pulling each team towards average
ITERATIONS = 40
MAX_GOALS = 10
MIN_TRAIN = 30  # minimum finished matches needed to fit anything


@dataclass
class Model:
    mu: float  # average goals per team per match
    home_adv: float  # multiplier for the home side
    attack: dict
    defence: dict
    names: dict
    n_matches: int

    def expected_goals(self, home_id: str, away_id: str) -> tuple[float, float]:
        ah = self.attack.get(home_id, 1.0)
        dh = self.defence.get(home_id, 1.0)
        aa = self.attack.get(away_id, 1.0)
        da = self.defence.get(away_id, 1.0)
        return self.mu * self.home_adv * ah * da, self.mu * aa * dh


def _pmf(lam: float) -> list[float]:
    p = math.exp(-lam)
    out = [p]
    for k in range(1, MAX_GOALS + 1):
        p *= lam / k
        out.append(p)
    return out


def outcome_probs(lam_home: float, lam_away: float) -> dict:
    """Turn two expected-goal numbers into match probabilities."""
    ph, pa = _pmf(lam_home), _pmf(lam_away)
    home = draw = away = over = btts = total = 0.0
    best = (0, 0, 0.0)
    for i, pi in enumerate(ph):
        for j, pj in enumerate(pa):
            p = pi * pj
            total += p
            if i > j:
                home += p
            elif i == j:
                draw += p
            else:
                away += p
            if i + j >= 3:
                over += p
            if i >= 1 and j >= 1:
                btts += p
            if p > best[2]:
                best = (i, j, p)
    return {
        "home": home / total,
        "draw": draw / total,
        "away": away / total,
        "over_2_5": over / total,
        "btts": btts / total,
        "likely_score": {"home": best[0], "away": best[1], "prob": best[2] / total},
    }


def fit(matches: list[dict], as_of: date | None = None) -> Model | None:
    """Fit ratings on matches played BEFORE as_of (default: all finished)."""
    ref = as_of or (date.today() + timedelta(days=1))
    rows = []
    names: dict[str, str] = {}
    for m in matches:
        if m.get("home_score") is None or m.get("away_score") is None:
            continue
        if not m.get("home_id") or not m.get("away_id"):
            continue
        d = date.fromisoformat(m["date"])
        if d >= ref:
            continue
        w = 0.5 ** ((ref - d).days / HALF_LIFE_DAYS)
        rows.append((m["home_id"], m["away_id"], m["home_score"], m["away_score"], w))
        names[m["home_id"]] = m["home"]
        names[m["away_id"]] = m["away"]

    if len(rows) < MIN_TRAIN:
        return None

    teams = sorted(names)
    att = {t: 1.0 for t in teams}
    dfn = {t: 1.0 for t in teams}
    total_w = sum(r[4] for r in rows)
    mu = sum(w * (gh + ga) for _, _, gh, ga, w in rows) / (2 * total_w)
    home_adv = 1.2

    for _ in range(ITERATIONS):
        # Attack: goals scored / goals expected at attack=1
        num, den = defaultdict(float), defaultdict(float)
        for H, A, gh, ga, w in rows:
            num[H] += w * gh
            den[H] += w * mu * home_adv * dfn[A]
            num[A] += w * ga
            den[A] += w * mu * dfn[H]
        att = {t: (num[t] + SHRINK * mu) / (den[t] + SHRINK * mu) for t in teams}

        # Defence: goals conceded / goals expected at defence=1
        num, den = defaultdict(float), defaultdict(float)
        for H, A, gh, ga, w in rows:
            num[H] += w * ga
            den[H] += w * mu * att[A]
            num[A] += w * gh
            den[A] += w * mu * home_adv * att[H]
        dfn = {t: (num[t] + SHRINK * mu) / (den[t] + SHRINK * mu) for t in teams}

        # Keep the league average at 1.0 so ratings stay comparable
        ma = sum(att.values()) / len(att)
        md = sum(dfn.values()) / len(dfn)
        att = {t: v / ma for t, v in att.items()}
        dfn = {t: v / md for t, v in dfn.items()}

        # Home advantage and base scoring rate
        home_exp = sum(w * mu * att[H] * dfn[A] for H, A, _, _, w in rows)
        home_adv = sum(w * gh for _, _, gh, _, w in rows) / home_exp
        tot_exp = sum(
            w * (home_adv * att[H] * dfn[A] + att[A] * dfn[H]) for H, A, _, _, w in rows
        )
        mu = sum(w * (gh + ga) for _, _, gh, ga, w in rows) / tot_exp

    return Model(mu, home_adv, att, dfn, names, len(rows))


def predict_match(finished: list[dict], m: dict) -> dict:
    """Predict one match using only results from BEFORE its date (no leakage)."""
    as_of = date.fromisoformat(m["date"])
    model = fit(finished, as_of=as_of)
    if model is None:
        return {"available": False, "reason": "Not enough finished matches yet to train the model."}
    lh, la = model.expected_goals(m["home_id"], m["away_id"])
    p = outcome_probs(lh, la)
    return {
        "available": True,
        "probs": {k: round(p[k], 3) for k in ("home", "draw", "away")},
        "expected_goals": {"home": round(lh, 2), "away": round(la, 2)},
        "likely_score": {
            "home": p["likely_score"]["home"],
            "away": p["likely_score"]["away"],
            "prob": round(p["likely_score"]["prob"], 3),
        },
        "over_2_5": round(p["over_2_5"], 3),
        "btts": round(p["btts"], 3),
        "trained_on": model.n_matches,
    }


# ---------------------------------------------------------------- backtest

def _outcome(gh: int, ga: int) -> int:
    """0 = home win, 1 = draw, 2 = away win."""
    return 0 if gh > ga else (1 if gh == ga else 2)


def _score(rows: list[tuple[list[float], int]]) -> dict:
    n = len(rows)
    acc = sum(1 for probs, y in rows if max(range(3), key=lambda k: probs[k]) == y) / n
    ll = -sum(math.log(max(probs[y], 1e-9)) for probs, y in rows) / n
    brier = sum(sum((probs[k] - (1 if k == y else 0)) ** 2 for k in range(3)) for probs, y in rows) / n
    return {"accuracy": round(acc, 3), "log_loss": round(ll, 3), "brier": round(brier, 3)}


def backtest(
    matches: list[dict], test_fraction: float = 0.4, refit_days: int = 7, league: str | None = None
) -> dict | None:
    """Walk-forward test: predict each match using only earlier results.

    Baseline = always predict the home/draw/away frequencies seen in the
    initial training period. The model has to beat this to be useful.
    """
    ms = sorted(
        (m for m in matches if m.get("home_score") is not None and m.get("away_score") is not None),
        key=lambda m: m["date"],
    )
    start = int(len(ms) * (1 - test_fraction))
    train0, test = ms[:start], ms[start:]
    if len(train0) < MIN_TRAIN or not test:
        return None

    counts = [0, 0, 0]
    for m in train0:
        counts[_outcome(m["home_score"], m["away_score"])] += 1
    base = [c / len(train0) for c in counts]

    model, fit_date = None, None
    model_rows, base_rows = [], []
    for m in test:
        if league and m.get("league") != league:
            continue  # train on everything, but score only this league
        d = date.fromisoformat(m["date"])
        if model is None or (d - fit_date).days >= refit_days:
            model, fit_date = fit(ms, as_of=d), d
        if model is None:
            continue
        lh, la = model.expected_goals(m["home_id"], m["away_id"])
        p = outcome_probs(lh, la)
        y = _outcome(m["home_score"], m["away_score"])
        model_rows.append(([p["home"], p["draw"], p["away"]], y))
        base_rows.append((base, y))

    if not model_rows:
        return None
    return {
        "matches_tested": len(model_rows),
        "model": _score(model_rows),
        "baseline": _score(base_rows),
    }


def build_report(finished: list[dict], league: str | None = None) -> dict:
    """Everything the Model page shows: team ratings + backtest.

    The model is trained on ALL matches; ratings and backtest are then
    shown for the clubs / matches of one league."""
    model = fit(finished)
    if model is None:
        return {"available": False, "reason": "Not enough finished matches yet to train the model."}
    shown = {
        t
        for m in finished
        if league is None or m.get("league") == league
        for t in (m.get("home_id"), m.get("away_id"))
    }
    ratings = [
        {
            "team_id": t,
            "team": model.names[t],
            "attack": round(model.attack[t], 2),
            "defence": round(model.defence[t], 2),
            "rating": round(model.attack[t] / model.defence[t], 2),
        }
        for t in model.names
        if t in shown
    ]
    ratings.sort(key=lambda r: r["rating"], reverse=True)
    return {
        "available": True,
        "trained_on": model.n_matches,
        "avg_goals_per_team": round(model.mu, 2),
        "home_advantage": round(model.home_adv, 2),
        "ratings": ratings,
        "backtest": backtest(finished, league=league),
    }