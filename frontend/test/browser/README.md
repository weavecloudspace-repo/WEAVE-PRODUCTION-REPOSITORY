# Dashboard startup browser regression suite

Opt-in checks with real Chromium and the production React startup boundary. No Playwright dependency is added to the app or ordinary Node tests. The separate fixture entry is only served by local Vite and is not imported into the production build.

From `frontend/`, start the isolated Vite dev server:

```shell
npm ci
VITE_API_URL=/api/v1 VITE_API_URL_DEV=/api/v1 npm run dev -- --host 127.0.0.1 --port 4177 --strictPort --open false
```

In another terminal:

```shell
python -m venv /tmp/weave-browser-venv
/tmp/weave-browser-venv/bin/pip install playwright
/tmp/weave-browser-venv/bin/python -m playwright install chromium
/tmp/weave-browser-venv/bin/python test/browser/dashboard_startup.py --scenario all
```

Use `WEAVE_BROWSER_EXECUTABLE` for an existing Chromium binary, `--scenario lifecycle` for focused tests, or `--scenario matrix --role teacher` for one role. `--list-routes` prints cases without opening a browser.

- **Lifecycle:** actual Strict Mode render of the shared boundary; deliberate test-only delays from session restoration to access check to Suspense to overlapping data; exactly one centered, unchanged overlay node; no exposed shell heading; body portal not pointer- or keyboard-interactive during startup; unmount of a pending request; wrong-tenant brand rejection and light/dark branding; failure, redirect, recovery deadline and retry; ordinary client navigation and section refresh. The phone case uses a 390px viewport, touch, reduced motion and emulated standalone display. An installed PWA on physical iOS/Android is a separate check.
- **Session fixtures:** real frontend ProtectedRoute and guards, with simulated expired access tokens, successful refresh, rejected restoration (401/403), wrong role and missing membership. Fake tokens exist only in this isolated test context.
- **Directory and whole-app mobile:** a slow browser-fixture response on the real Student Directory followed by pagination and search with no startup reactivation; three whole-app routes at 390px touch with standalone emulation, asserting that the older app-rendered splash is absent.
- **Report cards and teacher assignments:** successful class, periods, template, membership and report/assignment-row API fixtures. Both first open and hard refresh must reach the expected row without the global failure screen.
- **Route matrix:** discovers paths in the five route registrations and expands the generic academic workflow registry. One synthetic parameter combination represents each parameterized path; nested tabs and every parameter value are not implied. The fixture intentionally returns HTTP 503 for unsupplied domain data. This exercises error/empty/denial shell behavior; it cannot establish that real data loads successfully or that feature entitlements are valid. Redirects remain separate from in-place outcomes. Continue representative role, actual pull-to-refresh/filtering/pagination and deployment verification on staging.

**Do not use a development proxy connected to real data.** Only HTTP loopback origins are accepted, API requests are intercepted, and cross-origin requests are blocked. No live account or credentials are required.
