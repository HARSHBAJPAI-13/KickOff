# Kickoff

A football scores, tables and match-prediction web app. Live scores are pushed to the browser over Server-Sent Events, and a statistical model (Poisson attack/defence ratings) predicts every club match.

Built as a personal project with **FastAPI** and **React**. Kickoff is an independent project, not affiliated with any scores app. Data comes from the [football-data.org](https://www.football-data.org) free API.

**Live demo:** https://kickoff-cm1h.onrender.com

> The demo runs on a free host that sleeps when idle, so the first load can take up to a minute. Accounts are reset whenever the service restarts.

<!-- Add screenshots: put images in docs/screenshots/ and uncomment
![Matches page](docs/screenshots/matches.png)
![Match prediction](docs/screenshots/prediction.png)
![Model page](docs/screenshots/model.png)
-->

## Features

- **Live scores** pushed to the browser (Server-Sent Events), with automatic reconnect and a polling fallback
- **8 competitions:** Premier League, La Liga, Serie A, Bundesliga, Ligue 1, Champions League, World Cup, European Championship
- **Fixtures and results** by date, plus a competition overview (upcoming and latest results)
- **Tables**, including group tables for World Cup and Euros
- **Match pages:** score, goals and cards, lineups when available, and a **prediction**
- **Team pages:** squad, recent form (W/D/L), upcoming and recent matches
- **Prediction model** with a walk-forward backtest against a baseline (see below)
- **User accounts and favourite teams:** sign up, log in, follow teams, and see each team's next match and latest result
- **League search**, dark and light theme, and a demo mode that works without an API key
- **Docker deployment:** one container serves both the API and the built frontend

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React + Vite"] -- "REST (JSON)" --> API["FastAPI backend"]
    B -- "SSE live stream" --> API
    API --> C["TTL cache<br/>de-duplicates requests,<br/>serves stale data on error"]
    C --> P["Provider<br/>9 requests/min budget"]
    P --> F[("football-data.org<br/>free API")]
    P -. "no API key" .-> D["Demo data"]
    API --> M["Prediction model<br/>(Poisson ratings)"]
    M --> C
    API --> S[("SQLite<br/>users, sessions,<br/>favourites")]
```

The frontend never talks to football-data.org directly. The backend normalises the upstream responses into its own stable shapes, so the UI does not depend on the provider. All upstream calls go through one cache and a request budget, which keeps the app inside the free tier's limit of 10 requests per minute.

In development, Vite serves the frontend and forwards `/api` calls to the backend. In production, the backend serves the built frontend itself, so the whole app is one service with one address.

## Live updates (SSE)

The match list for today and each match page open one long-lived `EventSource` connection.

- The server sends a `snapshot` when you connect, an `update` (with what changed, such as a goal) whenever data changes, and a heartbeat every 20 s so proxies keep the connection open.
- Every open stream reads from the same cache, so 1 viewer or 100 viewers cost the upstream API about one request per minute per competition.
- A match stream ends by itself when the match is finished.
- If the stream is refused (rate limit, error), the page falls back to polling every 60 s.
- The data can never be fresher than the upstream API. The free tier may show scores with a delay.

## Prediction model

Each team gets an **attack** and a **defence** rating from past results. Expected goals for a match are:

```
home goals ~ mu * home_advantage * attack[home] * defence[away]
away goals ~ mu * attack[away] * defence[home]
```

- Ratings are fitted by iterative proportional fitting.
- **Time decay:** recent matches count more (half-life 120 days).
- **Shrinkage:** teams with few matches are pulled towards the average.
- A Poisson score matrix turns expected goals into win/draw/loss, over 2.5 goals, both-teams-to-score and the most likely score.
- One combined model is trained on the five leagues plus the Champions League. Champions League games link the leagues together, so a Barcelona vs Man City prediction is possible. Predictions cover club football only.
- **No leakage:** a prediction for a finished match uses only results from before that match.

**Evaluation.** The Model page runs a walk-forward backtest: every recent match is predicted using only earlier results, and the model is refitted every 7 days. It reports accuracy, log loss and Brier score next to a baseline that always predicts the overall home/draw/away frequencies. Football is noisy, and good models reach about 50-55% accuracy on 1X2 results, so judge the model by log loss and Brier score against the baseline, not by accuracy alone.

## Accounts and security

Built with the Python standard library only (SQLite, `hashlib`, `secrets`):

- Passwords are stored as salted **PBKDF2-HMAC-SHA256** hashes (600,000 iterations).
- Login sessions are random tokens. Only a **SHA-256 hash** of the token is stored, so a leaked database cannot be used to log in. Logging out revokes the session on the server, and sessions expire after 30 days.
- Failed logins are rate limited (8 per 10 minutes per IP and email).
- Logging in with an unknown email does the same work as a wrong password.
- IDs that go into upstream URLs are validated, and users can follow up to 30 teams.
- The static file server cannot read files outside the built frontend folder, and wrong `/api/...` addresses return a JSON 404 instead of the web page.

## Tech stack

| Layer | Tech |
|-------|------|
| Frontend | React 18, Vite, React Router |
| Backend | FastAPI, httpx, Pydantic |
| Live updates | Server-Sent Events (`EventSource`) |
| Data | football-data.org v4 (free tier) |
| Storage | SQLite (accounts and favourites) |
| Deployment | Docker (multi-stage build), Render |
| Tests | pytest (backend), Playwright (browser checks during development) |

## Run it locally

You need Python 3.10+ and Node 18+. It runs on built-in demo data if you do not add an API key.

**1. Backend**

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
uvicorn app.main:app --reload --port 8000
```

**2. Frontend** (in a second terminal)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

### Using real data

1. Get a free key at https://www.football-data.org/client/register
2. Put it in `backend/.env`:

```
FOOTBALL_DATA_API_KEY=your_key_here
```

3. Restart the backend. The "Demo mode" banner disappears.

Never put the key in `.env.example` and never commit `.env` (it is already in `.gitignore`).

### Configuration

| Variable | Purpose | Default |
|----------|---------|---------|
| `FOOTBALL_DATA_API_KEY` | football-data.org key. Empty means demo mode. | empty |
| `CORS_ORIGINS` | Allowed frontend origins, comma separated | `http://localhost:5173` |
| `DATABASE_PATH` | Where the SQLite accounts database lives | `backend/kickoff.db` |

## Deployment

The `Dockerfile` builds the React app in one stage, then runs the FastAPI backend in a slim Python image that also serves the built frontend. It runs as a non-root user and reads the `PORT` variable that hosting platforms set.

Run it locally with Docker:

```bash
docker build -t kickoff .
docker run -p 8000:8000 -e FOOTBALL_DATA_API_KEY=your_key kickoff
```

Then open http://localhost:8000.

The live demo runs as a Docker web service on Render's free plan, with `FOOTBALL_DATA_API_KEY` set as an environment variable and `/api/health` as the health check. Every push to `main` redeploys it.

When hosting behind a reverse proxy, turn off response buffering for `/api/stream/` so live updates are not delayed.

## Tests

```bash
cd backend
python -m pytest -q
```

The suite covers the cache, the prediction model (including leakage and backtest checks), the API, the real-API code paths with a fake upstream (no network needed), accounts and favourites, the live stream, and the static file server.

## API overview

| Endpoint | Description |
|----------|-------------|
| `GET /api/health` | Health check and demo-mode flag |
| `GET /api/leagues` | Competitions |
| `GET /api/leagues/{code}/standings` | Table (or group tables) |
| `GET /api/matches?league=PL&date=YYYY-MM-DD` | Matches on a day |
| `GET /api/matches/{id}` | Match with events and lineups |
| `GET /api/matches/{id}/prediction` | Match prediction |
| `GET /api/teams/{id}` | Squad, form, upcoming and recent matches |
| `GET /api/leagues/{code}/model` | Model report and backtest |
| `GET /api/competitions/{code}/overview` | Upcoming and latest results |
| `GET /api/stream/matches` | Live match list (SSE) |
| `GET /api/stream/matches/{id}` | Live match (SSE) |
| `POST /api/auth/signup`, `/login`, `/logout` | Accounts |
| `GET /api/me` | Current user |
| `GET /api/favorites`, `PUT/DELETE /api/favorites/{team_id}` | Favourite teams |
| `GET /api/favorites/matches` | Next match and latest result for each favourite |

FastAPI also serves interactive docs at `/docs`.

## Project structure

```
kickoff/
  Dockerfile         # multi-stage build: frontend, then API + built frontend
  .dockerignore
  backend/
    app/
      main.py        # routes, error handling, SSE endpoints
      provider.py    # football-data.org client, request budget, normalisation
      cache.py       # TTL cache with in-flight de-duplication and stale fallback
      model.py       # Poisson ratings, predictions, backtest
      live.py        # Server-Sent Events stream
      auth.py        # password hashing, sessions, login rate limit
      db.py          # SQLite schema
      static.py      # serves the built frontend in production
      demo_data.py   # sample data for running without a key
    tests/
  frontend/
    src/             # App.jsx, Account.jsx, SearchBox.jsx, components.jsx, api.js
```

## Limitations and future work

- Free-tier data: limited request rate and possible score delays. Lineups may not be included in the free plan.
- On the free host the database is not permanent, so accounts and favourites reset when the service restarts. A hosted database or a persistent disk would fix this.
- Accounts have no email verification or password reset yet. The login token is kept in browser storage, so always use HTTPS.
- Live streams run in one process. Running several backend workers would need a shared message layer such as Redis.
- The model uses goals only. Ideas: expected goals (xG) data, injuries, Elo-style ratings, and a per-team prediction history page.

## Acknowledgements

Match data by [football-data.org](https://www.football-data.org).