import { useEffect, useState } from "react";

const TOKEN_KEY = "kickoff_token";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage blocked: the user simply has to log in again next time */
  }
}

async function request(method, path, body) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = "";
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : j.detail?.[0]?.msg || "";
    } catch {
      /* response had no JSON body */
    }
    const err = new Error(detail || `Request failed (${res.status})`);
    err.status = res.status;
    err.detail = detail;
    throw err;
  }
  return res.json();
}

const get = (path) => request("GET", path);

export const api = {
  health: () => get("/api/health"),
  leagues: () => get("/api/leagues"),
  standings: (code) => get(`/api/leagues/${code}/standings`),
  matches: (league, date) => get(`/api/matches?league=${league}&date=${date}`),
  match: (id) => get(`/api/matches/${id}`),
  team: (id) => get(`/api/teams/${id}`),
  prediction: (id) => get(`/api/matches/${id}/prediction`),
  model: (code) => get(`/api/leagues/${code}/model`),
  overview: (code) => get(`/api/competitions/${code}/overview`),
  streamMatches: (league, date) => `/api/stream/matches?league=${league}&date=${date}`,
  streamMatch: (id) => `/api/stream/matches/${id}`,

  // accounts and favourite teams
  signup: (email, password, name) => request("POST", "/api/auth/signup", { email, password, name: name || null }),
  login: (email, password) => request("POST", "/api/auth/login", { email, password }),
  logout: () => request("POST", "/api/auth/logout"),
  config: () => get("/api/config"),
  google: (credential) => request("POST", "/api/auth/google", { credential }),
  verify: (email, code) => request("POST", "/api/auth/verify", { email, code }),
  resend: (email) => request("POST", "/api/auth/resend", { email }),
  me: () => get("/api/me"),
  favorites: () => get("/api/favorites"),
  addFavorite: (id, name) => request("PUT", `/api/favorites/${id}`, { name }),
  removeFavorite: (id) => request("DELETE", `/api/favorites/${id}`),
  favoriteMatches: () => get("/api/favorites/matches"),
};

/** Fetch data and optionally re-poll (for live scores). */
export function useFetch(fn, deps, pollMs = 0) {
  const [state, setState] = useState({ data: null, error: null, loading: true });

  useEffect(() => {
    let cancelled = false;
    const run = () =>
      fn()
        .then((data) => !cancelled && setState({ data, error: null, loading: false }))
        .catch((error) => !cancelled && setState((s) => ({ ...s, error, loading: false })));
    setState((s) => ({ ...s, loading: true }));
    run();
    const id = pollMs ? setInterval(run, pollMs) : null;
    return () => {
      cancelled = true;
      if (id) clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return state;
}

/**
 * Live data over Server-Sent Events, with plain polling as a safety net.
 *
 * - fn: the normal fetch (used when not live, and as the fallback)
 * - streamPath: the SSE URL, e.g. /api/stream/matches?league=PL
 * - enabled: false -> just fetch once (past or future days have nothing live)
 *
 * Returns { data, error, loading, live, change } where `live` is true while the
 * stream is connected and `change` is the latest goal/status event (or null).
 */
export function useLive(fn, streamPath, deps, enabled = true) {
  const [state, setState] = useState({ data: null, error: null, loading: true, live: false, change: null });

  useEffect(() => {
    let cancelled = false;
    let es = null;
    let pollId = null;

    const poll = () =>
      fn()
        .then((data) => !cancelled && setState((s) => ({ ...s, data, error: null, loading: false })))
        .catch((error) => !cancelled && setState((s) => ({ ...s, error, loading: false })));
    const startPolling = () => {
      if (cancelled || pollId) return;
      setState((s) => ({ ...s, live: false }));
      poll();
      pollId = setInterval(poll, 60000);
    };

    setState({ data: null, error: null, loading: true, live: false, change: null });

    if (!enabled || typeof EventSource === "undefined") {
      poll(); // nothing live to follow: one normal request
      return () => {
        cancelled = true;
      };
    }

    es = new EventSource(streamPath);
    const read = (e) => {
      try {
        return JSON.parse(e.data);
      } catch {
        return null;
      }
    };
    es.onopen = () => !cancelled && setState((s) => ({ ...s, live: true }));
    es.addEventListener("snapshot", (e) => {
      const p = read(e);
      if (p && !cancelled) setState((s) => ({ ...s, data: p.data, error: null, loading: false, live: true }));
    });
    es.addEventListener("update", (e) => {
      const p = read(e);
      if (p && !cancelled)
        setState((s) => ({ ...s, data: p.data, error: null, loading: false, change: p.changes?.[0] || s.change }));
    });
    es.addEventListener("done", () => {
      es.close(); // match finished: nothing more will change
      if (!cancelled) setState((s) => ({ ...s, live: false }));
    });
    es.onerror = () => {
      if (cancelled) return;
      if (es.readyState === EventSource.CLOSED) {
        // the server refused the stream (rate limit, error...): fall back to polling
        startPolling();
      } else {
        // the browser is reconnecting by itself; keep showing the last data
        setState((s) => ({ ...s, live: false }));
      }
    };

    return () => {
      cancelled = true;
      if (es) es.close();
      if (pollId) clearInterval(pollId);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return state;
}

const pad = (n) => String(n).padStart(2, "0");

/** YYYY-MM-DD in the user's LOCAL time zone (toISOString would use UTC). */
export function isoDay(offset = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** Move a YYYY-MM-DD string forwards or backwards by some days. */
export function shiftDay(day, delta) {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + delta);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}