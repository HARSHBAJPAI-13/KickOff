import { Link } from "react-router-dom";

/** Loading / error line for a useFetch() state. Shows nothing when all is fine. */
export function Status({ state }) {
  if (state.loading && !state.data) return <p className="muted">Loading...</p>;
  if (state.error?.status === 429)
    return <p className="error">Too many requests to the data provider. Wait about a minute, then refresh.</p>;
  if (state.error?.status === 404) return <p className="error">Not found.</p>;
  if (state.error) return <p className="error">Could not load data. Is the backend running?</p>;
  return null;
}

/** Small "Live" badge shown while the real-time stream is connected. */
export function LiveBadge({ live, change }) {
  if (!live && !change) return null;
  return (
    <p className="muted small livebar">
      {live && (
        <span className="livebadge">
          <span className="livedot" /> Live
        </span>
      )}
      {change && (
        <span className="lastchange">
          {change.kind === "goal" ? "Goal" : "Update"}: {change.home} {change.home_score ?? "-"} -{" "}
          {change.away_score ?? "-"} {change.away}
        </span>
      )}
    </p>
  );
}

export function TeamLink({ id, name }) {
  if (!id) return <span>{name}</span>;
  return (
    <Link to={`/team/${id}`} className="teamlink">
      {name}
    </Link>
  );
}

export function MatchRow({ m }) {
  const live = m.status === "IN_PLAY" || m.status === "PAUSED";
  const hasScore = m.home_score !== null && m.home_score !== undefined;
  return (
    <Link to={`/match/${m.id}`} className="match">
      <span className="time">{live ? "LIVE" : m.status === "FINISHED" ? "FT" : m.time}</span>
      <span className="team right">{m.home}</span>
      <span className={live ? "score live" : "score"}>
        {hasScore ? `${m.home_score} - ${m.away_score}` : "vs"}
      </span>
      <span className="team">{m.away}</span>
    </Link>
  );
}