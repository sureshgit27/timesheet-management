# Phase 4 — React Frontend Foundation

This overlay is compatible with the completed Phase 3 API. It installs a React/Vite application with an authenticated, responsive, dark-themed shell; Axios JWT handling; role-based navigation and route protection; API-backed read-only views; and automated tests.

## 1. Install (Windows PowerShell)

Keep your Phase 1–3 source and database. Commit or back up existing frontend changes first. Extract this archive at the monorepo root, not inside frontend. Package/configuration/entrypoint files and any same-named source modules will be replaced. Other files remain untouched. No backend source, migration, database, secrets, or environment files are included.

```powershell
cd E:\AIPro\timesheet-management
git status --short
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase4.zip" -DestinationPath . -Force
cd frontend
node -v
npm ci
```

Use Node.js 22.12+ (or 20.19+ on Node 20). The lockfile fixes dependency versions. No global Tailwind CLI is needed; Tailwind 4 is integrated through the Vite plugin.

Check frontend/.env (preserve other settings):
```dotenv
VITE_API_BASE_URL=http://localhost:8000/api/v1
```

The URL is public configuration; never put passwords or JWT secrets in a VITE_ variable. Use localhost consistently for the development frontend and API, not a mix of localhost and 127.0.0.1. Phase 3 backend must permit the frontend origin http://localhost:5173 with CORS credentials. Keep the backend's existing working MySQL and JWT configuration unchanged. Local development cookies use the existing Phase 3 settings. Production deployments require HTTPS, the appropriate secure cookie configuration, an explicitly trusted origin, and browser routing fallback to index.html. The frontend and API should be deployed on the same host (e.g. a reverse proxy) so that the readable CSRF cookie is available to the frontend. No security claim substitutes for deployment testing.

## 2. Automated verification

```powershell
cd E:\AIPro\timesheet-management\frontend
npm run lint
npm test
npm run build
```

Expected: ESLint succeeds, three Vitest files / 38 tests pass, Vite creates dist/. Tests cover session state, cookie/CSRF behavior, refresh handling, request retries, authorization failures, and route guards. Automated tests use simulated requests and DOM rendering, not a live MySQL browser integration.

## 3. Start the application

Backend terminal:
```powershell
cd E:\AIPro\timesheet-management\backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend terminal:
```powershell
cd E:\AIPro\timesheet-management\frontend
npm run dev
```

Open http://localhost:5173. If Vite reports port 5173 in use, stop the conflicting process before restarting; strictPort prevents silent use of an untrusted origin. If localhost resolves only to IPv6 on your machine, run Uvicorn with --host localhost instead. Do not change the frontend API hostname to 127.0.0.1 alone.

## 4. Auth contract

| Responsibility | Implementation |
|---|---|
| Sign in | POST /api/v1/auth/login (email and password) |
| Employee registration | POST /api/v1/auth/register (full_name, email, password) |
| Restore session / refresh | POST /api/v1/auth/refresh, cookies + X-CSRF-Token |
| Sign out | POST /api/v1/auth/logout, cookies + X-CSRF-Token |
| Protected requests | Authorization: Bearer ACCESS_TOKEN |
| Access token storage | In JavaScript memory only |
| Refresh token storage | Phase 3 HTTP-only cookie |
| CSRF token | Read timesheet_csrf cookie; send exact value as X-CSRF-Token |
| Concurrent refresh | One in-flight refresh per session; serialize cookie operations per tab and via Web Locks across tabs where supported |
| Forbidden responses | 403 is not retried; do not refresh authorization failures |
| Failed refresh | Session invalidates on 401/403; transient network failure offers retry |
| Sign-out failures | Local credentials cleared immediately; server revocation failure reported |

A non-secret sign-out flag and non-secret session event in localStorage coordinate tabs. No access token, refresh token, CSRF token, password, or personal data is put in localStorage or sessionStorage. When Web Locks/storage are unavailable, cross-tab coordination is best effort. Access-token revocation semantics remain those of Phase 3; clearing frontend memory is not a guarantee of immediate revocation of an already issued JWT.

## 5. Roles and routes

| Route | Admin | Manager | Employee |
|---|---|---|---|
| /dashboard | Global overview | Team overview | Personal overview |
| /projects | All accessible projects | Managed projects | Assigned projects |
| /projects/:id | Backend scope | Backend scope | Backend scope |
| /timesheets | Global history | Team history | Personal history |
| /timesheets/:id | Backend scope | Backend scope | Backend scope |
| /users | Users | My team | Denied |
| /clients | Clients | Denied | Denied |
| /approvals | Denied | Pending team approvals | Denied |

The backend remains the security boundary. The route guards and hidden links improve UX but cannot grant privileges. Dashboard and list views fetch real data from paginated API endpoints; they show loading, error, empty, filter and pagination states. Phase 4 includes read-only detail pages, with weekly entry, approval actions, CRUD forms, advanced analytics and CSV UI reserved for Phase 5.

## 6. Local acceptance checklist

Use your existing Phase 3 accounts and non-production test data. Do not publish or share credentials.
- [ ] Existing backend health and database readiness succeed.
- [ ] npm ci, npm run lint, npm test (38), npm run build all succeed.
- [ ] An unauthenticated visit to /dashboard redirects to /login.
- [ ] Admin signs in; Users and Clients plus accessible project/timesheet data appear.
- [ ] Refresh (F5); login is restored from the refresh cookie without needing a password.
- [ ] Manager sees My team, Projects, Timesheets, and Pending approvals; no Clients navigation.
- [ ] Employee sees assigned projects and personal timesheets; /users, /clients and /approvals are forbidden.
- [ ] Project and timesheet detail links load real records; no mock totals.
- [ ] Expired access token is refreshed once and the request retried. In a disposable dev session, optionally shorten the existing configured access-token lifespan and restart the API, then sign in and wait for the token expiry; restore settings after testing.
- [ ] Browser DevTools shows no JWT in localStorage/sessionStorage; refresh cookie is HTTP-only, and refresh requests contain the CSRF header. Do not copy or share token values.
- [ ] Sign out; reloading a private URL returns to login. On a healthy server, cookie logout completes. A network failure warns that server revocation is unconfirmed.
- [ ] Employee registration accepts valid details and cannot choose an elevated role.
- [ ] Narrow screen layout allows opening and closing navigation and reading data.
- [ ] Original backend regression suite still passes; do not reset/reseed the existing database.

## 7. Completion and version control

Confirm Phase 4 only after the local checks pass. If you maintain a shared application version, update APP_VERSION in your backend environment and example to 0.4.0 in accordance with the existing project convention, and rerun backend tests. Keep .env out of Git.

```powershell
cd E:\AIPro\timesheet-management
git status --short
git diff --stat
git add frontend docs/phase4-frontend.md
git diff --cached --stat
git commit -m "Phase 4: React frontend foundation and JWT session management"
git tag -a v0.4.0 -m "Phase 4 - React Frontend Foundation"
```

## 8. Verification performed for the delivered overlay

Frontend ESLint, Vitest (38 tests), Vite production build passed in the build environment. Phase 3 FastAPI authentication contract was separately exercised in-process for all three roles against a disposable SQLite database (login, credentialed CORS, HTTP-only cookie, rotation with CSRF, current-user lookup, logout). No changes were made to the user's MySQL database. Live browser smoke testing was not completed because the browser executable was unavailable in the build environment; use the local acceptance checklist.
