# Jobs coverage freshness — acceptance before implementation

A historical batch can be internally consistent while becoming stale at read time. The owner must not see a current advancement rate or an all-clear badge when coverage is stale or has missing detailed scopes. Preserve the original cohort counts and immutable batch; do not publish, rerun collection, or rewrite historical evidence on a read.

Use the existing fictional source fixture through the real snapshot, reconcile/supervise and shadow publisher in a disposable private directory. Give all required scopes recent successful observations in one run and old successful observations in another, with one verified submitted role and a later advanced milestone. Use the existing isolated signed-session adapter and a real browser.

- Fresh complete coverage: the API and Jobs tab show the verified 100% rate for the one-role fictional cohort. Action desk shows complete coverage.
- Stale coverage: the stored batch still contains its historical 100% rate; the served view marks coverage stale and the Jobs tab says Rate unavailable, while the Action desk shows a source-gap banner. Replay and reload must not mutate the batch, owner binding, or audit history.
- A legacy complete snapshot without the three detailed LinkedIn scopes remains readable. Missing observations are unknown, not complete, and neither the Action desk nor the Jobs tab implies complete coverage. Preserve historical data and closure reasons.
- Anonymous and wrong-owner requests remain rejected. Keep the current read-only staged publisher, existing regression suites, and live scheduler/cutover settings unchanged.

## Observed outcomes

Baseline at `6223d33` reproduced both defects through the actual local API and rendered Jobs views: stale coverage still served 100% and had no source-gap banner; the legacy snapshot showed Covered despite missing scopes. The fresh cohort passed. After the change, all three scenarios passed at a 390 px browser viewport: fresh 100%, stale unavailable with a gap and unchanged historical 100%, legacy unavailable with Unknown coverage and a gap. All three preserved the batch, audit count and owner; anonymous requests returned 401, wrong-owner requests 403, and no browser page errors were observed. This used disposable private SQLite databases, the existing fictional fixture extended with an explicitly fictional milestone, and an installed Chrome executable. No external sources or production data were accessed.

Existing Node tests: 14/14; typecheck and build passed. Existing Python suite: 9/9 with Python 3.11 and the installed compatible Playwright Chromium. The first attempt under Python 3.12's older Playwright/Chromium failed to launch its browser; the independent three-scenario workflow used explicit installed Chrome, and the full suite passed using the already installed compatible interpreter. No new test files, mocks, runtime database commits, deployment or schedule change.
