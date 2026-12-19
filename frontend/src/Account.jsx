import { createContext, useContext, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, getToken, setToken, useFetch } from "./api.js";
import { MatchRow, TeamLink } from "./components.jsx";

const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

/** Holds the logged-in user and their followed teams for the whole app. */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(!getToken()); // with no saved token there is nothing to check
  const [favorites, setFavorites] = useState([]); // [{ team_id, team_name }]

  // On page load: if we have a saved token, find out who it belongs to.
  useEffect(() => {
    if (!getToken()) return;
    api
      .me()
      .then(setUser)
      .catch((e) => {
        if (e.status === 401) setToken(null); // expired or revoked
      })
      .finally(() => setReady(true));
  }, []);

  // Whenever the user changes, load (or clear) their followed teams.
  useEffect(() => {
    if (!user) {
      setFavorites([]);
      return;
    }
    api.favorites().then(setFavorites).catch(() => {});
  }, [user]);

  const finish = ({ token, user }) => {
    setToken(token);
    setUser(user);
  };
  const login = async (email, password) => finish(await api.login(email, password));
  const signup = async (email, password, name) => finish(await api.signup(email, password, name));
  const logout = async () => {
    try {
      await api.logout();
    } catch {
      /* even if the server is unreachable, forget the token here */
    }
    setToken(null);
    setUser(null);
  };

  const isFavorite = (id) => favorites.some((f) => f.team_id === String(id));
  const toggleFavorite = async (id, name) => {
    id = String(id);
    if (isFavorite(id)) {
      await api.removeFavorite(id);
      setFavorites((fs) => fs.filter((f) => f.team_id !== id));
    } else {
      await api.addFavorite(id, name);
      setFavorites((fs) => [...fs, { team_id: id, team_name: name }]);
    }
  };

  return (
    <AuthContext.Provider
      value={{ user, ready, favorites, isFavorite, toggleFavorite, login, signup, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

/** Log in / Sign up button, or the user's name and Log out. Lives in the top bar. */
export function UserMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  if (!user) return <Link to="/login" className="ghost btn">Log in</Link>;
  return (
    <div className="usermenu">
      <span className="muted small username">{user.name}</span>
      <button
        className="ghost"
        onClick={async () => {
          await logout();
          navigate("/");
        }}
      >
        Log out
      </button>
    </div>
  );
}

/** The Follow / Following button on a team page. */
export function FollowButton({ id, name }) {
  const { user, isFavorite, toggleFavorite } = useAuth();
  const [busy, setBusy] = useState(false);
  if (!id) return null;
  if (!user) return <Link to="/login" className="ghost btn">☆ Log in to follow</Link>;
  const on = isFavorite(id);
  return (
    <button
      className={on ? "ghost btn on" : "ghost btn"}
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await toggleFavorite(id, name);
        } catch {
          /* the button simply stays as it was */
        } finally {
          setBusy(false);
        }
      }}
    >
      {on ? "★ Following" : "☆ Follow"}
    </button>
  );
}

/** One page for both /login and /signup. */
export function AuthPage({ mode }) {
  const { user, login, signup } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const isSignup = mode === "signup";

  // Already logged in (or just logged in): go to the favourites page.
  useEffect(() => {
    if (user) navigate("/favorites", { replace: true });
  }, [user, navigate]);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (isSignup && password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      if (isSignup) await signup(email, password, name);
      else await login(email, password);
    } catch (err) {
      setError(err.detail || "Something went wrong. Is the backend running?");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card pad authform" onSubmit={submit}>
      <h2 className="teamname">{isSignup ? "Create account" : "Log in"}</h2>
      {isSignup && (
        <label>
          Name (optional)
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={50} autoComplete="name" />
        </label>
      )}
      <label>
        Email
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoComplete="email"
        />
      </label>
      <label>
        Password
        <input
          type="password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={isSignup ? "new-password" : "current-password"}
          minLength={isSignup ? 8 : undefined}
        />
      </label>
      {error && <p className="error">{error}</p>}
      <button className="primary" type="submit" disabled={busy}>
        {busy ? "Please wait..." : isSignup ? "Create account" : "Log in"}
      </button>
      <p className="muted small">
        {isSignup ? (
          <>Already have an account? <Link to="/login" className="underline">Log in</Link></>
        ) : (
          <>New here? <Link to="/signup" className="underline">Create an account</Link></>
        )}
      </p>
    </form>
  );
}

/** Followed teams, each with its next match and latest result. */
export function FavoritesPage() {
  const { user, ready, favorites, toggleFavorite } = useAuth();
  // Refresh every 45s: cheap, because the backend caches team data for 10 minutes.
  const data = useFetch(
    () => (user ? api.favoriteMatches() : Promise.resolve(null)),
    [user?.id, favorites.length],
    45000
  );

  if (!ready) return <p className="muted">Loading...</p>;
  if (!user)
    return (
      <div className="card pad">
        <h2 className="teamname">Favourites</h2>
        <p className="muted">Log in to follow teams and see their next match and latest result here.</p>
        <div className="row">
          <Link to="/login" className="ghost btn">Log in</Link>
          <Link to="/signup" className="ghost btn">Create account</Link>
        </div>
      </div>
    );

  const byId = {};
  (data.data?.teams || []).forEach((t) => {
    byId[String(t.id)] = t;
  });

  return (
    <>
      <h2 className="teamname">Your teams</h2>
      {favorites.length === 0 && (
        <p className="muted">
          You are not following any team yet. Open a team from the{" "}
          <Link to="/standings/PL" className="underline">tables</Link> and press Follow.
        </p>
      )}
      {data.data?.incomplete && (
        <p className="muted small">
          Some teams are still loading because of the data provider's request limit. They will appear
          within a minute or two.
        </p>
      )}
      {favorites.map((f) => {
        const t = byId[f.team_id];
        return (
          <div className="card pad favteam" key={f.team_id}>
            <div className="teamhead">
              <h3><TeamLink id={f.team_id} name={f.team_name} /></h3>
              <button className="ghost" onClick={() => toggleFavorite(f.team_id, f.team_name)}>
                Unfollow
              </button>
            </div>
            {t && !t.unavailable ? (
              <>
                <p className="muted small">Next match</p>
                <div className="card">
                  {t.upcoming[0] ? <MatchRow m={t.upcoming[0]} /> : <p className="muted pad">None scheduled.</p>}
                </div>
                <p className="muted small">Latest result</p>
                <div className="card">
                  {t.recent[0] ? <MatchRow m={t.recent[0]} /> : <p className="muted pad">No results yet.</p>}
                </div>
              </>
            ) : t ? (
              <p className="muted">Could not load this team right now.</p>
            ) : (
              <p className="muted">{data.loading ? "Loading..." : "Will load shortly."}</p>
            )}
          </div>
        );
      })}
    </>
  );
}