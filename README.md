# Kickoff

A football scores, tables and match-prediction web app. Live scores are pushed to the browser over Server-Sent Events, and a statistical model (Poisson attack/defence ratings) predicts every club match.

**Live demo:** https://kickoff-cm1h.onrender.com
(Hosted on a free plan: the first load after a quiet period can take up to a minute while the server wakes up.)

Built as a personal project with **FastAPI** and **React**. Kickoff is an independent project, not affiliated with any scores app. Data comes from the [football-data.org](https://www.football-data.org) free API.

<!-- Add screenshots: put images in docs/screenshots/ and uncomment
![Home page](docs/screenshots/home.png)
![Match prediction](docs/screenshots/prediction.png)
![Model page](docs/screenshots/model.png)
-->

## Features

- **Three-column home page:** your followed teams and competitions on the left, the day's matches grouped by competition in the centre (with crests, a date bar, and Live / By time / search filters), and a league table with predictions on the right
- **Live scores** pushed to the browser (Server-Sent Events), with automatic reconnect and a polling fallback
- **8 competitions:** Premier League, La Liga, Serie A, Bundesliga, Ligue 1, Champions League, World Cup, European Championship
- **Local-time days:** matches are shown for the visitor's own day and time zone
- **Tables**, including group tables for World Cup and Euros
- **Match pages:** score, goals and cards, lineups when available, and a **prediction**
- **Team pages:** squad, recent form (W/D/L), upcoming and recent matches
- **Prediction model** with a walk-forward backtest against a baseline (see below)
- **Accounts:** sign up with email and password, or **Continue with Google**. Follow teams and see each team's next match and latest result
- **One account per mailbox:** Gmail variants such as `h.arsh@gmail.com` and `harsh+2@gmail.com` count as the same account
- **League search**, dark and light theme, and a demo mode that works without an API key

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React + Vite"] -- "REST (JSON)" --> API["FastAPI backend"]
    B -- "SSE live stream" --> API
    B -- "Google sign-in button" --> G["Google"]
    API -- "verifies ID token" --> G
    API --> C["TTL cache<br/>de-duplicates requests,<br/>serves stale data on error"]
    C --> P["Provider<br/>9 requests/min budget"]
    P --> F[("football-data.org<br/>free API")]
    P -. "no API key" .-> D["Demo data"]
    API --> M["Prediction model<br/>(Poisson ratings)"]
    M --> C
    API --> S[("SQLite<br/>users, sessions,<br/>favourites")]
```

The frontend never talks to football-data.org directly. The backend normalises the upstream responses into its own stable shapes, so the UI does not depend on the provider. All upstream calls go through one cache and a request budget, which keeps the app inside the free tier's limit of 10 requests per minute.

The home page uses a single upstream request per day (`/matches` for all competitions at once), so adding competitions does not add API calls.

## Live updates (SSE)

The match list for today and each match page open one long-lived `EventSource` connection.

- The server sends a `snapshot` when you connect, an `update` (with what changed, such as a goal) whenever data changes, and a heartbeat every 20 s so proxies keep the connection open.
- Every open stream reads from the same cache, so 1 viewer or 100 viewers cost the upstream API about one request per minute.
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

Built mostly on the Python standard library (SQLite, `hashlib`, `secrets`):

- Passwords are stored as salted **PBKDF2-HMAC-SHA256** hashes (600,000 iterations).
- Login sessions are random tokens. Only a **SHA-256 hash** of the token is stored, so a leaked database cannot be used to log in. Logging out revokes the session on the server, and sessions expire after 30 days.
- Failed logins are rate limited (8 per 10 minutes per IP and email).
- Logging in with an unknown email does the same work as a wrong password.
- **Google sign-in:** the browser gets a signed ID token from Google, and the backend verifies its signature, expiry, issuer and audience with `google-auth` before issuing its own session. No client secret is needed.
- **Account linking:** if a Google sign-in matches an existing password account (same mailbox), the accounts are linked, the old password is switched off and old sessions are revoked. Password sign-ups never verify the email, so this stops someone pre-registering another person's address.
- **One account per mailbox:** emails are reduced to a canonical key (lowercase, `+tag` removed, dots ignored and `googlemail.com` mapped for Gmail) and the database keeps that key unique.
- IDs that go into upstream URLs are validated, and users can follow up to 30 teams.

## Tech stack

| Layer | Tech |
|-------|------|
| Frontend | React 18, Vite, React Router |
| Backend | FastAPI, httpx, Pydantic |
| Live updates | Server-Sent Events (`EventSource`) |
| Data | football-data.org v4 (free tier) |
| Storage | SQLite (accounts and favourites) |
| Auth | PBKDF2 passwords, opaque session tokens, Google Identity Services |
| Deployment | Docker, Render |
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

### Turning on "Continue with Google"

1. In [Google Cloud Console](https://console.cloud.google.com) create a project, set up the OAuth consent screen (External), then create an **OAuth client ID** of type **Web application**.
2. Add these **Authorised JavaScript origins**: `http://localhost:5173` and your deployed site's address. Leave redirect URIs empty.
3. Put the client ID in `backend/.env`:

```
GOOGLE_CLIENT_ID=your-id.apps.googleusercontent.com
```

4. Restart the backend. The button appears on the login and sign-up pages. Without a client ID, Google login is simply off and email sign-in still works.
5. While the consent screen is in "Testing", only listed test users can sign in. Publish the app to let everyone in (basic name and email sign-in needs no review).

### Configuration

| Variable | Purpose | Default |
|----------|---------|---------|
| `FOOTBALL_DATA_API_KEY` | football-data.org key. Empty means demo mode. | empty |
| `GOOGLE_CLIENT_ID` | Enables Google sign-in. Empty means off. | empty |
| `CORS_ORIGINS` | Allowed frontend origins, comma separated | `http://localhost:5173` |
| `DATABASE_PATH` | Where the SQLite accounts database lives | `backend/kickoff.db` |

## Deployment

The repository includes a multi-stage `Dockerfile`: it builds the React app, then the FastAPI backend serves the built files and the API from one address (no CORS setup needed).

Deployed on Render as a Docker web service:

1. Create a **Web Service** from the GitHub repository, runtime **Docker**.
2. Add the environment variables `FOOTBALL_DATA_API_KEY` and (optional) `GOOGLE_CLIENT_ID`.
3. Set the health check path to `/api/health`.
4. Every push to `main` redeploys automatically.

Run a single backend process, because live streams live in memory. The free plan sleeps after about 15 minutes without traffic, and its disk is not permanent, so **accounts and favourites reset when the service restarts**. For real use, move the accounts to a hosted database such as PostgreSQL or attach a persistent disk.

## Tests

```bash
cd backend
python -m pytest -q
```

The suite covers the cache, the prediction model (including leakage and backtest checks), the API, the real-API code paths with a fake upstream (no network needed), accounts and favourites, email aliases and database upgrades, Google sign-in with a simulated verifier, the live stream, the day view, and serving the built frontend.

## API overview

| Endpoint | Description |
|----------|-------------|
| `GET /api/leagues` | Competitions |
| `GET /api/leagues/{code}/standings` | Table (or group tables) |
| `GET /api/day?date=YYYY-MM-DD` | All competitions' matches around a day (home page) |
| `GET /api/matches?league=PL&date=YYYY-MM-DD` | Matches of one competition on a day |
| `GET /api/matches/{id}` | Match with events and lineups |
| `GET /api/matches/{id}/prediction` | Match prediction |
| `GET /api/teams/{id}` | Squad, form, upcoming and recent matches |
| `GET /api/leagues/{code}/model` | Model report and backtest |
| `GET /api/competitions/{code}/overview` | Upcoming and latest results |
| `GET /api/stream/day`, `/api/stream/matches`, `/api/stream/matches/{id}` | Live updates (SSE) |
| `POST /api/auth/signup`, `/login`, `/google`, `/logout` | Accounts |
| `GET /api/config` | Public settings (Google client ID) |
| `GET /api/me` | Current user |
| `GET /api/favorites`, `PUT/DELETE /api/favorites/{team_id}` | Favourite teams |
| `GET /api/favorites/matches` | Next match and latest result for each favourite |
| `GET /api/health` | Health check |

FastAPI also serves interactive docs at http://localhost:8000/docs.

## Project structure

```
kickoff/
  Dockerfile
  backend/
    app/
      main.py          # routes, error handling, SSE endpoints
      provider.py      # football-data.org client, request budget, normalisation
      cache.py         # TTL cache with in-flight de-duplication and stale fallback
      model.py         # Poisson ratings, predictions, backtest
      day.py           # all-competitions day view for the home page
      live.py          # Server-Sent Events stream
      auth.py          # password hashing, sessions, Google linking, login rate limit
      google_login.py  # verifies Google ID tokens
      emails.py        # canonical email (one account per mailbox)
      db.py            # SQLite schema and automatic upgrades
      static.py        # serves the built frontend in production
      demo_data.py     # sample data for running without a key
    tests/
  frontend/
    src/               # App.jsx, Home.jsx, Account.jsx, SearchBox.jsx, components.jsx, api.js
```

## Limitations and future work

- Free-tier data: limited request rate and possible score delays. Lineups may not be included in the free plan.
- Accounts have no email verification or password reset yet. The login token is kept in browser storage, so use HTTPS when deploying.
- SQLite on a free host is not permanent (see Deployment).
- Live streams run in one process. Running several backend workers would need a shared message layer such as Redis.
- The model uses goals only. Ideas: expected goals (xG) data, injuries, Elo-style ratings, and a per-team prediction history page.
- Not built yet: news and TV listings (no free data source), editable followed leagues.
- When hosting behind a reverse proxy, turn off response buffering for `/api/stream/`.

## Acknowledgements

Match data by [football-data.org](https://www.football-data.org).
