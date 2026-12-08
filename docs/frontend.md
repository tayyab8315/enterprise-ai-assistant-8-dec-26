# Phase 11 — React frontend

Run the backend first, following the identity, conversation and enterprise workflow guides. Set CHAT_API_ENABLED=true in the backend .env, apply application migrations and initialize PostgreSQL checkpoints. Configure model and authorized business resources as appropriate.

With Node.js 22.12 or newer:
```bash
cd frontend
npm install
npm run dev
```
Open the Vite URL (normally http://127.0.0.1:5173). The development proxy forwards /api to http://127.0.0.1:8000. For production, serve the built dist and reverse proxy /api to the backend with the prefix stripped, same-origin HTTPS, restrictive CSP and other security headers. No frontend credentials or model keys are needed. Do not expose the development server to untrusted networks.

The UI uses React, TypeScript, Vite, Markdown/GFM without raw HTML, links rendered as text and images suppressed (no remote content). Session JWT and current displayed messages are memory-only, never written to localStorage/sessionStorage. Session expiry and HTTP 401 clear the workspace; logout immediately clears local state and attempts server revocation. In-flight requests are aborted on unmount; aborting browser fetch does not cancel server execution. Only a single in-flight workspace action is permitted. Sensitive previously displayed data cannot be retroactively revoked.

New chats and server conversation listing work against the authenticated chat API. On reopening a conversation only saved turn metadata is displayed, since the backend intentionally withholds historical questions and answers. The server still maintains semantic context. No fabricated history or workflow stages. Current response tables support local pagination of returned rows (not retrieval of additional DB rows), exact string/integer display (integers beyond JavaScript's safe range are serialized as strings; floating-point values retain ordinary floating-point precision), and bar/line chart data with exact numeric strings in the detail table. Chart coordinates use approximate JavaScript numbers. The Run & CSV action submits a new question and downloads the server's fresh authorized CSV response; it does not export cached records. The server can return partial results, which the UI labels explicitly. Document citation locations are rendered as provided in the answer; no clickable original source download API is available.

Run npm run build and npm test after installing dependencies. Document upload/management, administrative dashboard, authorized SQL/trace visibility, complete historical transcript, benchmark dashboard, browser E2E and production hardening remain pending. UI interface labels are English; user input and answer direction are auto-detected and backend answer language is preserved.
