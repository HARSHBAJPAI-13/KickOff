import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useFetch } from "./api.js";

/** Search box in the top bar: find a competition by name, country or code. */
export default function SearchBox() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const leagues = useFetch(api.leagues, []);

  const needle = q.trim().toLowerCase();
  const results = (leagues.data || []).filter(
    (l) => !needle || `${l.name} ${l.country} ${l.code}`.toLowerCase().includes(needle)
  );

  const close = () => {
    setOpen(false);
    setQ("");
  };

  return (
    <div className="search">
      <input
        type="search"
        className="searchinput"
        placeholder="Search leagues..."
        aria-label="Search leagues"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "Escape") e.target.blur();
        }}
      />
      {open && (
        // preventDefault keeps focus in the input, so clicking a link still works
        <div className="searchmenu" onMouseDown={(e) => e.preventDefault()}>
          {results.length === 0 && <p className="muted small pad">No league found.</p>}
          {results.map((l) => (
            <div className="searchitem" key={l.code}>
              <strong>{l.name}</strong> <span className="muted small">{l.country}</span>
              <div className="searchlinks">
                <Link to={`/?league=${l.code}`} onClick={close}>Matches</Link>
                <Link to={`/standings/${l.code}`} onClick={close}>Table</Link>
                <Link to={`/competition/${l.code}`} onClick={close}>Results</Link>
                {l.model && <Link to={`/model/${l.code}`} onClick={close}>Model</Link>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}