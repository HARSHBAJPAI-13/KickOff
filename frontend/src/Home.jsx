import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, isoDay, shiftDay, useFetch, useLive } from "./api.js";
import { LiveBadge, Status } from "./components.jsx";
import { useAuth } from "./Account.jsx";

const LIVE = new Set(["IN_PLAY", "PAUSED"]);
const FINISHED = new Set(["FINISHED", "AWARDED"]);
const SPECIAL = { POSTPONED: "PP", SUSPENDED: "SUSP", CANCELLED: "CANC" };

const pad = (n) => String(n).padStart(2, "0");

/** The visitor's LOCAL calendar day of a UTC timestamp, as YYYY-MM-DD. */
function localDay(iso) {
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Kickoff in the visitor's own time zone, e.g. "6:00 PM". */
function localTime(m) {
  if (!m.kickoff) return m.time;
  return new Date(m.kickoff).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function dayLabel(day, today) {
  if (day === today) return "Today";
  if (day === shiftDay(today, -1)) return "Yesterday";
  if (day === shiftDay(today, 1)) return "Tomorrow";
  return new Date(`${day}T12:00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}

async function getDay(day) {
  const res = await fetch(`/api/day?date=${day}`);
  if (!res.ok) {
    const err = new Error(`Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

const initials = (name) =>
  (name || "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0])
    .join("")
    .toUpperCase();

/** Team or competition badge. Falls back to initials when there is no image. */
export function Crest({ src, name = "", size = 22 }) {
  const [bad, setBad] = useState(false);
  useEffect(() => setBad(false), [src]);
  if (src && !bad)
    return (
      <img
        className="crest"
        style={{ width: size, height: size }}
        src={src}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => setBad(true)}
      />
    );
  return (
    <span className="crest crestfb" style={{ width: size, height: size, fontSize: Math.round(size * 0.42) }}>
      {initials(name)}
    </span>
  );
}

function FixtureRow({ m, showComp }) {
  const live = LIVE.has(m.status);
  const hasScore = m.home_score != null && m.away_score != null;
  let pill = null;
  if (live)
    pill = (
      <span className="pill livepill">
        <span className="livedot" /> LIVE
      </span>
    );
  else if (FINISHED.has(m.status)) pill = <span className="pill">FT</span>;
  else if (SPECIAL[m.status]) pill = <span className="pill">{SPECIAL[m.status]}</span>;
  return (
    <Link to={`/match/${m.id}`} className="fx">
      <span className="fxleft">{pill || (showComp ? <span className="fxcomp muted">{m.competition}</span> : null)}</span>
      <span className="fxteam right">{m.home}</span>
      <Crest src={m.home_crest} name={m.home} />
      <span className={live ? "fxscore live" : hasScore ? "fxscore" : "fxscore time"}>
        {hasScore ? `${m.home_score} - ${m.away_score}` : localTime(m)}
      </span>
      <Crest src={m.away_crest} name={m.away} />
      <span className="fxteam">{m.away}</span>
    </Link>
  );
}

function Group({ title, emblem, count, open, onToggle, children }) {
  return (
    <section className="panel group">
      <button className="grouphead" onClick={onToggle} aria-expanded={open}>
        <Crest src={emblem} name={title} size={22} />
        <span className="grouptitle">{title}</span>
        <span className="count">{count}</span>
        <span className={open ? "caret up" : "caret"}>▾</span>
      </button>
      {open && <div>{children}</div>}
    </section>
  );
}

function FollowedTeams({ crests }) {
  const { user, ready, favorites } = useAuth();
  const [all, setAll] = useState(false);
  const shown = all ? favorites : favorites.slice(0, 5);
  return (
    <section className="panel">
      <h3 className="paneltitle">Followed teams</h3>
      {!ready ? (
        <p className="muted pad small">Loading...</p>
      ) : !user ? (
        <div className="pad">
          <p className="muted small">Log in to follow your teams and see them here.</p>
          <Link to="/login" className="ghost btn">Log in</Link>
        </div>
      ) : favorites.length === 0 ? (
        <p className="muted pad small">
          Open a team page and press Follow. Your teams will show up here.
        </p>
      ) : (
        <>
          <ul className="sidelist">
            {shown.map((f) => (
              <li key={f.team_id}>
                <Link to={`/team/${f.team_id}`} className="sideitem">
                  <Crest src={crests[f.team_id]} name={f.team_name} size={22} />
                  <span>{f.team_name}</span>
                </Link>
              </li>
            ))}
          </ul>
          {favorites.length > 5 && (
            <button className="showall" onClick={() => setAll(!all)}>
              {all ? "Show less" : `Show all (${favorites.length})`} <span className={all ? "caret up" : "caret"}>▾</span>
            </button>
          )}
        </>
      )}
    </section>
  );
}

function CompetitionList({ comps, league, onPick }) {
  return (
    <section className="panel desktoponly">
      <h3 className="paneltitle">Competitions</h3>
      <ul className="sidelist">
        <li>
          <button className={league === "ALL" ? "sideitem on" : "sideitem"} onClick={() => onPick("ALL")}>
            <span className="crest crestfb" style={{ width: 22, height: 22 }}>★</span>
            <span>All competitions</span>
          </button>
        </li>
        {comps.map((c) => (
          <li key={c.code}>
            <button className={league === c.code ? "sideitem on" : "sideitem"} onClick={() => onPick(c.code)}>
              <Crest src={c.emblem} name={c.name} size={22} />
              <span>{c.name}</span>
              {c.count > 0 && <span className="count">{c.count}</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function TableCard({ code, leagues }) {
  const known = leagues.some((l) => l.code === code);
  const table = useFetch(() => (known ? api.standings(code) : Promise.resolve([])), [code, known]);
  const name = leagues.find((l) => l.code === code)?.name || code;
  const rows = table.data || [];
  // World Cup / Euros have several groups: show the first one
  const first = rows.length && rows[0].group ? rows.filter((r) => r.group === rows[0].group) : rows;
  return (
    <section className="panel">
      <h3 className="paneltitle">
        Table <span className="muted small">{name}</span>
      </h3>
      {table.error ? (
        <p className="muted pad small">Table unavailable right now.</p>
      ) : table.loading && !table.data ? (
        <p className="muted pad small">Loading...</p>
      ) : first.length === 0 ? (
        <p className="muted pad small">No table for this competition.</p>
      ) : (
        <table className="minitable">
          <thead>
            <tr><th>#</th><th className="left">Team</th><th>P</th><th>GD</th><th>Pts</th></tr>
          </thead>
          <tbody>
            {first.slice(0, 10).map((r) => (
              <tr key={r.team}>
                <td>{r.position}</td>
                <td className="left">
                  {r.team_id ? <Link to={`/team/${r.team_id}`} className="teamlink">{r.team}</Link> : r.team}
                </td>
                <td>{r.played}</td>
                <td>{r.goal_diff > 0 ? `+${r.goal_diff}` : r.goal_diff}</td>
                <td><strong>{r.points}</strong></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {known && (
        <Link to={`/standings/${code}`} className="panelfoot">Full table &rarr;</Link>
      )}
    </section>
  );
}

export default function Home() {
  // The chosen competition lives in the URL (?league=CL) so search results can link to it
  const [params, setParams] = useSearchParams();
  const league = params.get("league") || "ALL";
  const setLeague = (code) => setParams(code === "ALL" ? {} : { league: code });

  const today = isoDay(0);
  const [day, setDay] = useState(today);
  const [liveOnly, setLiveOnly] = useState(false);
  const [byTime, setByTime] = useState(false);
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState(() => new Set());
  const { user, favorites } = useAuth();

  const leagues = useFetch(api.leagues, []);
  // Today: the server pushes changes over a live stream. Other days: one normal request.
  const data = useLive(() => getDay(day), `/api/stream/day?date=${day}`, [day], day === today);

  // The server sends the day before and after too; keep only matches on the visitor's local day.
  const dayMatches = useMemo(
    () => (data.data || []).filter((m) => !m.kickoff || localDay(m.kickoff) === day),
    [data.data, day]
  );

  const comps = useMemo(() => {
    const map = new Map();
    (leagues.data || []).forEach((l) => map.set(l.code, { code: l.code, name: l.name, emblem: null, count: 0 }));
    dayMatches.forEach((m) => {
      if (!m.league) return;
      const c = map.get(m.league) || { code: m.league, name: m.competition || m.league, emblem: null, count: 0 };
      c.count += 1;
      c.emblem = c.emblem || m.competition_emblem;
      map.set(m.league, c);
    });
    return [...map.values()];
  }, [leagues.data, dayMatches]);

  const crests = useMemo(() => {
    const out = {};
    dayMatches.forEach((m) => {
      if (m.home_crest) out[m.home_id] = m.home_crest;
      if (m.away_crest) out[m.away_id] = m.away_crest;
    });
    return out;
  }, [dayMatches]);

  const q = query.trim().toLowerCase();
  const shown = useMemo(
    () =>
      dayMatches.filter(
        (m) =>
          (league === "ALL" || m.league === league) &&
          (!liveOnly || LIVE.has(m.status)) &&
          (!q || [m.home, m.away, m.competition].some((s) => (s || "").toLowerCase().includes(q)))
      ),
    [dayMatches, league, liveOnly, q]
  );

  const liveCount = dayMatches.filter((m) => LIVE.has(m.status)).length;

  const favIds = useMemo(() => new Set(favorites.map((f) => f.team_id)), [favorites]);
  const favMatches = useMemo(
    () => dayMatches.filter((m) => favIds.has(m.home_id) || favIds.has(m.away_id)),
    [dayMatches, favIds]
  );

  const groups = useMemo(() => {
    const map = new Map();
    shown.forEach((m) => {
      if (!map.has(m.league))
        map.set(m.league, { code: m.league, name: m.competition || m.league, emblem: m.competition_emblem, matches: [] });
      map.get(m.league).matches.push(m);
    });
    const order = (leagues.data || []).map((l) => l.code);
    const rank = (code) => (order.indexOf(code) < 0 ? 99 : order.indexOf(code));
    return [...map.values()].sort((a, b) => rank(a.code) - rank(b.code) || a.name.localeCompare(b.name));
  }, [shown, leagues.data]);

  const flat = useMemo(
    () => [...shown].sort((a, b) => (a.kickoff || a.time).localeCompare(b.kickoff || b.time)),
    [shown]
  );

  const toggle = (code) =>
    setCollapsed((s) => {
      const n = new Set(s);
      n.has(code) ? n.delete(code) : n.add(code);
      return n;
    });
  const allHidden = groups.length > 0 && groups.every((g) => collapsed.has(g.code));
  const tableCode = league === "ALL" ? "PL" : league;

  return (
    <div className="home3">
      <aside className="homecol leftcol">
        <FollowedTeams crests={crests} />
        <CompetitionList comps={comps} league={league} onPick={setLeague} />
      </aside>

      <div className="homecol centercol">
        <div className="chips">
          {[{ code: "ALL", name: "All" }, ...(leagues.data || [])].map((l) => (
            <button key={l.code} className={l.code === league ? "tab active" : "tab"} onClick={() => setLeague(l.code)}>
              {l.name}
            </button>
          ))}
        </div>

        <section className="panel">
          <div className="datenav">
            <button className="roundbtn" onClick={() => setDay(shiftDay(day, -1))} aria-label="Previous day">&lsaquo;</button>
            <div className="datecenter">
              <label className="datelabel">
                <span>{dayLabel(day, today)} <span className="caret">▾</span></span>
                <input
                  type="date"
                  value={day}
                  aria-label="Pick a date"
                  onChange={(e) => e.target.value && setDay(e.target.value)}
                  onClick={(e) => {
                    try {
                      e.currentTarget.showPicker?.();
                    } catch {
                      /* the browser has no picker: typing a date still works */
                    }
                  }}
                />
              </label>
              {day !== today && (
                <button className="ghost" onClick={() => setDay(today)}>Today</button>
              )}
            </div>
            <button className="roundbtn" onClick={() => setDay(shiftDay(day, 1))} aria-label="Next day">&rsaquo;</button>
          </div>
          <div className="filterbar">
            <button className={liveOnly ? "pillbtn on" : "pillbtn"} onClick={() => setLiveOnly(!liveOnly)}>
              <span className="livedot" /> Live{liveCount > 0 && <span className="count"> {liveCount}</span>}
            </button>
            <button className={byTime ? "pillbtn on" : "pillbtn"} onClick={() => setByTime(!byTime)}>
              By time
            </button>
            <input
              className="filterinput"
              placeholder="Filter teams or leagues"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="Filter matches"
            />
          </div>
        </section>

        <Status state={data} />
        <LiveBadge live={data.live} change={data.change} />

        {user && favorites.length > 0 && (
          <section className="panel">
            {favMatches.length === 0 ? (
              <p className="muted center pad small">No favourites playing {day === today ? "today" : "on this day"}.</p>
            ) : (
              <>
                <h3 className="paneltitle">Your teams</h3>
                {favMatches.map((m) => <FixtureRow key={m.id} m={m} showComp />)}
              </>
            )}
          </section>
        )}

        {!byTime && groups.length > 0 && (
          <div className="center">
            <button
              className="pillbtn"
              onClick={() => setCollapsed(allHidden ? new Set() : new Set(groups.map((g) => g.code)))}
            >
              {allHidden ? "Show all" : "Hide all"} <span className={allHidden ? "caret" : "caret up"}>▾</span>
            </button>
          </div>
        )}

        {data.data && shown.length === 0 && (
          <p className="muted center pad">
            {liveOnly
              ? "No live matches right now."
              : q
              ? "Nothing matches your filter."
              : "No matches on this day."}
          </p>
        )}

        {byTime ? (
          shown.length > 0 && (
            <section className="panel">
              {flat.map((m) => <FixtureRow key={m.id} m={m} showComp />)}
            </section>
          )
        ) : (
          groups.map((g) => (
            <Group
              key={g.code}
              title={g.name}
              emblem={g.emblem}
              count={g.matches.length}
              open={!collapsed.has(g.code)}
              onToggle={() => toggle(g.code)}
            >
              {g.matches.map((m) => <FixtureRow key={m.id} m={m} />)}
            </Group>
          ))
        )}
      </div>

      <aside className="homecol rightcol">
        <TableCard code={tableCode} leagues={leagues.data || []} />
        <section className="panel">
          <h3 className="paneltitle">Predictions</h3>
          <p className="muted pad small" style={{ paddingTop: 0 }}>
            Open any club match to see win probabilities from the Kickoff model.{" "}
            <Link to="/model/PL" className="underline">How it works</Link>
          </p>
        </section>
      </aside>
    </div>
  );
}