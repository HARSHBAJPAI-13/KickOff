import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes, useParams, useSearchParams } from "react-router-dom";
import { api, isoDay, shiftDay, useFetch, useLive } from "./api.js";
import SearchBox from "./SearchBox.jsx";
import { LiveBadge, MatchRow, Status, TeamLink } from "./components.jsx";
import { AuthPage, AuthProvider, FavoritesPage, FollowButton, UserMenu } from "./Account.jsx";

function Layout({ children }) {
  const [dark, setDark] = useState(() => localStorage.getItem("theme") !== "light");
  const health = useFetch(api.health, []);

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);

  return (
    <>
      <header className="topbar">
        <Link to="/" className="brand">Kickoff</Link>
        <nav>
          <NavLink to="/">Matches</NavLink>
          <NavLink to="/standings/PL">Tables</NavLink>
          <NavLink to="/model/PL">Model</NavLink>
          <NavLink to="/favorites">Favourites</NavLink>
        </nav>
        <SearchBox />
        <UserMenu />
        <button className="ghost" onClick={() => setDark(!dark)} aria-label="Toggle theme">
          {dark ? "Light" : "Dark"}
        </button>
      </header>
      {health.data?.demo_mode && (
        <div className="banner">Demo mode: showing sample data. Add an API key in backend/.env for real data.</div>
      )}
      <main>{children}</main>
    </>
  );
}

function LeagueTabs({ current, base, onlyModel = false }) {
  const leagues = useFetch(api.leagues, []);
  return (
    <div className="tabs">
      {(leagues.data || []).filter((l) => !onlyModel || l.model).map((l) => (
        <Link key={l.code} to={`${base}/${l.code}`} className={l.code === current ? "tab active" : "tab"}>
          {l.name}
        </Link>
      ))}
    </div>
  );
}

function Home() {
  // The chosen competition lives in the URL (?league=CL) so search results can link to it
  const [params, setParams] = useSearchParams();
  const league = params.get("league") || "PL";
  const setLeague = (code) => setParams({ league: code });
  const today = isoDay(0);
  const [day, setDay] = useState(today);
  const leagues = useFetch(api.leagues, []);
  // Today: the server pushes changes over a live stream (SSE). Other days: one normal request.
  const matches = useLive(
    () => api.matches(league, day),
    api.streamMatches(league, day),
    [league, day],
    day === today
  );

  return (
    <>
      <div className="tabs">
        {(leagues.data || []).map((l) => (
          <button key={l.code} className={l.code === league ? "tab active" : "tab"} onClick={() => setLeague(l.code)}>
            {l.name}
          </button>
        ))}
      </div>
      <div className="daybar">
        <button className="ghost" onClick={() => setDay(shiftDay(day, -1))}>&larr;</button>
        <div className="daypick">
          <input
            type="date"
            className="datepick"
            value={day}
            onChange={(e) => e.target.value && setDay(e.target.value)}
          />
          {day !== today && (
            <button className="ghost" onClick={() => setDay(today)}>Today</button>
          )}
        </div>
        <button className="ghost" onClick={() => setDay(shiftDay(day, 1))}>&rarr;</button>
      </div>
      <Status state={matches} />
      <LiveBadge live={matches.live} change={matches.change} />
      <div className="card">
        {matches.data?.length === 0 && <p className="muted pad">No matches on this day.</p>}
        {matches.data?.map((m) => <MatchRow key={m.id} m={m} />)}
      </div>
      <p className="muted small">
        <Link to={`/competition/${league}`} className="underline">
          See the latest results and upcoming matches of this competition &rarr;
        </Link>
      </p>
    </>
  );
}

function Standings() {
  const { code = "PL" } = useParams();
  const table = useFetch(() => api.standings(code), [code]);

  // Leagues have one table; World Cup / Euros have one table per group.
  const groups = [];
  (table.data || []).forEach((r) => {
    const name = r.group || "";
    let g = groups.find((x) => x.name === name);
    if (!g) {
      g = { name, rows: [] };
      groups.push(g);
    }
    g.rows.push(r);
  });

  return (
    <>
      <LeagueTabs current={code} base="/standings" />
      <Status state={table} />
      {table.data?.length === 0 && <p className="muted">No table available for this competition yet.</p>}
      {groups.map((g) => (
        <div key={g.name}>
          {g.name && <h3 className="section">{g.name}</h3>}
          <div className="card scroll">
            <table>
              <thead>
                <tr><th>#</th><th className="left">Team</th><th>P</th><th>W</th><th>D</th><th>L</th><th>GD</th><th>Pts</th></tr>
              </thead>
              <tbody>
                {g.rows.map((r) => (
                  <tr key={r.team}>
                    <td>{r.position}</td>
                    <td className="left"><TeamLink id={r.team_id} name={r.team} /></td>
                    <td>{r.played}</td><td>{r.won}</td><td>{r.drawn}</td><td>{r.lost}</td>
                    <td>{r.goal_diff > 0 ? `+${r.goal_diff}` : r.goal_diff}</td>
                    <td><strong>{r.points}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </>
  );
}

function CompetitionPage() {
  const { code = "PL" } = useParams();
  const data = useFetch(() => api.overview(code), [code]);
  const o = data.data;
  return (
    <>
      <LeagueTabs current={code} base="/competition" />
      <Status state={data} />
      {o && (
        <>
          <h3 className="section">Upcoming</h3>
          <div className="card">
            {o.upcoming.length === 0 && <p className="muted pad">No upcoming matches found.</p>}
            {o.upcoming.map((m) => (
              <div key={m.id}>
                <p className="muted small datehead">{m.date}</p>
                <MatchRow m={m} />
              </div>
            ))}
          </div>
          <h3 className="section">Latest results</h3>
          <div className="card">
            {o.recent.length === 0 && <p className="muted pad">No results found.</p>}
            {o.recent.map((m) => (
              <div key={m.id}>
                <p className="muted small datehead">{m.date}</p>
                <MatchRow m={m} />
              </div>
            ))}
          </div>
          <p className="muted small">
            <Link to="/" className="underline">&larr; Back to matches by date</Link>
          </p>
        </>
      )}
    </>
  );
}

const ICON = { GOAL: "Goal", YELLOW_CARD: "Yellow", RED_CARD: "Red", YELLOW_RED_CARD: "2nd Yellow" };

function LineupColumn({ title, lineup }) {
  return (
    <div>
      <h4>
        {title}
        {lineup?.formation ? ` (${lineup.formation})` : ""}
      </h4>
      {lineup ? (
        <>
          <ul className="players">
            {lineup.starting.map((p, i) => (
              <li key={i}>
                <span className="num">{p.number ?? "-"}</span>
                <span>{p.name}</span>
                <span className="muted pos">{p.position}</span>
              </li>
            ))}
          </ul>
          {lineup.bench.length > 0 && (
            <>
              <h5 className="muted">Bench</h5>
              <ul className="players">
                {lineup.bench.map((p, i) => (
                  <li key={i}>
                    <span className="num">{p.number ?? "-"}</span>
                    <span>{p.name}</span>
                    <span className="muted pos">{p.position}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      ) : (
        <p className="muted">Not available.</p>
      )}
    </div>
  );
}

function Prediction({ id, m }) {
  const pred = useFetch(() => api.prediction(id), [id]);
  const p = pred.data;
  if (pred.error?.status === 429)
    return <p className="muted">Prediction will load once the data limit resets (about a minute).</p>;
  if (pred.error?.status === 404)
    return <p className="muted">No prediction for this match. The model covers club football only: Premier League, La Liga, Serie A, Bundesliga, Ligue 1 and Champions League.</p>;
  if (pred.error) return <p className="muted">Prediction could not be loaded.</p>;
  if (!p) return <p className="muted">Loading prediction...</p>;
  if (!p.available) return <p className="muted">{p.reason}</p>;

  const pct = (x) => `${Math.round(x * 100)}%`;
  const keys = ["home", "draw", "away"];
  const pick = keys.reduce((a, b) => (p.probs[b] > p.probs[a] ? b : a));
  const finished = m.home_score != null && m.away_score != null;
  const actual = !finished ? null : m.home_score > m.away_score ? "home" : m.home_score < m.away_score ? "away" : "draw";

  return (
    <>
      <div className="probbar" role="img" aria-label="Win probabilities">
        {keys.map((k) => (
          <div key={k} className={`seg ${k}`} style={{ flexGrow: Math.max(p.probs[k], 0.04) }}>
            {pct(p.probs[k])}
          </div>
        ))}
      </div>
      <div className="problabels muted">
        <span>{m.home} win</span>
        <span>Draw</span>
        <span>{m.away} win</span>
      </div>
      <ul className="facts">
        <li>Expected goals: <strong>{p.expected_goals.home} - {p.expected_goals.away}</strong></li>
        <li>Most likely score: <strong>{p.likely_score.home} - {p.likely_score.away}</strong> ({pct(p.likely_score.prob)})</li>
        <li>Over 2.5 goals: <strong>{pct(p.over_2_5)}</strong></li>
        <li>Both teams score: <strong>{pct(p.btts)}</strong></li>
      </ul>
      {actual && (
        <p className={actual === pick ? "hit" : "miss"}>
          {actual === pick ? "The model's top pick was correct." : "The model's top pick was wrong."}
        </p>
      )}
      <p className="muted small">
        Trained on {p.trained_on} earlier matches{finished ? " (only results from before this match)" : ""}.
        Probabilities are estimates, not certainties. <Link to="/model/PL" className="underline">How it works</Link>
      </p>
    </>
  );
}

function MatchPage() {
  const { id } = useParams();
  // The server pushes updates and closes the stream by itself once the match is finished
  const match = useLive(() => api.match(id), api.streamMatch(id), [id], true);
  const m = match.data;
  const hasLineups = m?.lineups && (m.lineups.home || m.lineups.away);
  return (
    <>
      <Link to="/" className="muted">&larr; Back</Link>
      <Status state={match} />
      {m && (
        <div className="card pad">
          <p className="muted center">{m.date} - {m.status}</p>
          <LiveBadge live={match.live} change={null} />
          <div className="scoreboard">
            <TeamLink id={m.home_id} name={m.home} />
            <strong>{m.home_score ?? "-"} : {m.away_score ?? "-"}</strong>
            <TeamLink id={m.away_id} name={m.away} />
          </div>
          <h3>Events</h3>
          {m.events?.length ? (
            <ul className="events">
              {m.events.map((e, i) => (
                <li key={i}>
                  <span className="min">{e.minute}'</span>
                  <span className="tag">{ICON[e.type] || e.type}</span>
                  <span>{e.player} ({e.team})</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No events yet.</p>
          )}
          <h3>Prediction</h3>
          <Prediction id={id} m={m} />
          <h3>Lineups</h3>
          {hasLineups ? (
            <div className="lineups">
              <LineupColumn title={m.home} lineup={m.lineups.home} />
              <LineupColumn title={m.away} lineup={m.lineups.away} />
            </div>
          ) : (
            <p className="muted">
              Lineups are not available for this match. They usually appear shortly before kick-off,
              and the free data plan may not include them.
            </p>
          )}
        </div>
      )}
    </>
  );
}

const POSITION_ORDER = ["Goalkeeper", "Defence", "Midfield", "Offence"];

/** "W", "D" or "L" from this team's point of view; null if no score. */
function resultFor(m, teamId) {
  if (m.home_score == null || m.away_score == null) return null;
  const isHome = m.home_id === teamId;
  const mine = isHome ? m.home_score : m.away_score;
  const theirs = isHome ? m.away_score : m.home_score;
  if (mine > theirs) return "W";
  if (mine < theirs) return "L";
  return "D";
}

function TeamPage() {
  const { id } = useParams();
  const team = useFetch(() => api.team(id), [id]);
  const t = team.data;

  const form = t ? t.recent.map((m) => resultFor(m, t.id)).filter(Boolean) : [];

  const groups = {};
  (t?.squad || []).forEach((p) => {
    if (!groups[p.position]) groups[p.position] = [];
    groups[p.position].push(p);
  });
  const positions = [
    ...POSITION_ORDER.filter((p) => groups[p]),
    ...Object.keys(groups).filter((p) => !POSITION_ORDER.includes(p)),
  ];

  return (
    <>
      <Link to="/standings/PL" className="muted">&larr; Tables</Link>
      <Status state={team} />
      {t && (
        <>
          <div className="card pad">
            <div className="teamhead">
              <h2 className="teamname">{t.name}</h2>
              <FollowButton id={t.id} name={t.name} />
            </div>
            <p className="muted">
              {[t.league, t.venue, t.founded && `Founded ${t.founded}`, t.coach && `Coach: ${t.coach}`]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {form.length > 0 && (
              <div className="form">
                <span className="muted">Form</span>
                {form.map((r, i) => (
                  <span key={i} className={`chip ${r}`}>{r}</span>
                ))}
              </div>
            )}
          </div>

          <h3 className="section">Upcoming</h3>
          <div className="card">
            {t.upcoming.length === 0 && <p className="muted pad">No upcoming matches found.</p>}
            {t.upcoming.map((m) => <MatchRow key={m.id} m={m} />)}
          </div>

          <h3 className="section">Recent results</h3>
          <div className="card">
            {t.recent.length === 0 && <p className="muted pad">No recent results found.</p>}
            {t.recent.map((m) => <MatchRow key={m.id} m={m} />)}
          </div>

          <h3 className="section">Squad</h3>
          {t.squad.length === 0 && <p className="muted">Squad not available.</p>}
          {positions.map((pos) => (
            <div className="card pad squad" key={pos}>
              <h4>{pos}</h4>
              <ul className="players">
                {groups[pos].map((p, i) => (
                  <li key={i}>
                    <span>{p.name}</span>
                    <span className="muted pos">{p.nationality}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </>
      )}
    </>
  );
}

function Metric({ label, model, baseline, lowerIsBetter, percent }) {
  const fmt = (v) => (percent ? `${(v * 100).toFixed(1)}%` : v.toFixed(3));
  const better = lowerIsBetter ? model < baseline : model > baseline;
  return (
    <div className="card pad metric">
      <p className="muted small">{label}</p>
      <p className={better ? "big good" : "big"}>{fmt(model)}</p>
      <p className="muted small">Baseline: {fmt(baseline)}</p>
    </div>
  );
}

function ModelPage() {
  const { code = "PL" } = useParams();
  const report = useFetch(() => api.model(code), [code]);
  const r = report.data;
  const bt = r?.backtest;
  return (
    <>
      <LeagueTabs current={code} base="/model" onlyModel />
      <Status state={report} />
      {r && !r.available && <p className="muted">{r.reason}</p>}
      {r?.available && (
        <>
          <div className="card pad">
            <h2 className="teamname">Prediction model</h2>
            <p className="muted">
              Each team gets an attack and a defence rating from this season's results, with recent
              matches counting more. The ratings give expected goals for both sides, and a Poisson
              distribution turns those into win, draw and loss probabilities. Trained on {r.trained_on} matches.
              League average: {r.avg_goals_per_team} goals per team per game, home advantage x{r.home_advantage}.
            </p>
          </div>

          <h3 className="section">Backtest</h3>
          {bt ? (
            <>
              <div className="metrics">
                <Metric label="Accuracy (higher is better)" model={bt.model.accuracy} baseline={bt.baseline.accuracy} percent />
                <Metric label="Log loss (lower is better)" model={bt.model.log_loss} baseline={bt.baseline.log_loss} lowerIsBetter />
                <Metric label="Brier score (lower is better)" model={bt.model.brier} baseline={bt.baseline.brier} lowerIsBetter />
              </div>
              <p className="muted small">
                Each of the last {bt.matches_tested} matches was predicted using only results from before it.
                The baseline always predicts the league's overall home/draw/away frequencies. Predicting the
                right result in about half of football matches is typical for good models.
              </p>
            </>
          ) : (
            <p className="muted">Not enough matches for a backtest yet.</p>
          )}

          <h3 className="section">Team ratings</h3>
          <div className="card scroll">
            <table>
              <thead>
                <tr><th>#</th><th className="left">Team</th><th>Attack</th><th>Defence</th><th>Rating</th></tr>
              </thead>
              <tbody>
                {r.ratings.map((t, i) => (
                  <tr key={t.team_id}>
                    <td>{i + 1}</td>
                    <td className="left"><TeamLink id={t.team_id} name={t.team} /></td>
                    <td>{t.attack.toFixed(2)}</td>
                    <td>{t.defence.toFixed(2)}</td>
                    <td><strong>{t.rating.toFixed(2)}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">
            1.00 is the league average. Higher attack is better, lower defence is better (it means fewer goals conceded).
            Rating = attack / defence.
          </p>
        </>
      )}
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Layout>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/standings" element={<Standings />} />
          <Route path="/standings/:code" element={<Standings />} />
          <Route path="/match/:id" element={<MatchPage />} />
          <Route path="/team/:id" element={<TeamPage />} />
          <Route path="/login" element={<AuthPage mode="login" />} />
          <Route path="/signup" element={<AuthPage mode="signup" />} />
          <Route path="/favorites" element={<FavoritesPage />} />
          <Route path="/competition" element={<CompetitionPage />} />
          <Route path="/competition/:code" element={<CompetitionPage />} />
          <Route path="/model" element={<ModelPage />} />
          <Route path="/model/:code" element={<ModelPage />} />
          <Route path="*" element={<p className="muted">Page not found.</p>} />
        </Routes>
      </Layout>
    </AuthProvider>
  );
}