# Private Jobs workspace

Open **Jobs workspace** in the signed-in overview, or visit `/jobs`. **Overview** returns to `/#overview` in one click. Setting `JOBS_DB` enables discovery from the owner API. The Jobs routes require the same authenticated principal, the configured dashboard owner and the owner recorded inside the separate Jobs database.

## Run locally

Use Python 3.11 or newer. The worker uses the Python standard library. The signed-in browser adapter and the browser acceptance suite also use Playwright. Configure the existing dashboard authentication adapter according to [deployment instructions](DEPLOYMENT.md). The test cookie adapter is for isolated fixtures.

From the dashboard checkout, set `DASHBOARD_OWNER_ID` to the principal returned by your verified adapter. Reuse that exact value for new snapshots and the Jobs database. Each database belongs to one owner.

```sh
umask 077
export JOBS_OWNER_ID="${DASHBOARD_OWNER_ID:?Set the authenticated dashboard owner first}"
export JOBS_DESKTOP="$HOME/Desktop/jobs"
export JOBS_DB="$HOME/.local/share/dots-jobs/jobs.sqlite"
export JOBS_SNAPSHOT="$HOME/.local/share/dots-jobs/snapshot.json"
mkdir -p "$(dirname "$JOBS_DB")"
bin/jobs-rec snapshot --since 2026-10-03 --until 2026-12-01 --output "$JOBS_SNAPSHOT"
bin/jobs-rec reconcile --input "$JOBS_SNAPSHOT" --mode dry-run
bin/jobs-rec supervise --job jobs-reconcile --mode read-only --input "$JOBS_SNAPSHOT"
```

The supervisor returns the run ID and staged batch ID. Substitute those values in the commands below. To recover after a worker exits, use `supervise --run "$run_id"` with the same job and mode after the old lease expires. A paused checkpoint stays paused until the worker acknowledges resume. Reusing a control request ID returns its receipt.

```sh
bin/jobs-rec control status --run "$run_id"
bin/jobs-rec control pause --run "$run_id" --request pause-001
bin/jobs-rec control resume --run "$run_id" --request resume-001
bin/jobs-rec control cancel --run "$run_id" --request cancel-001
bin/jobs-rec publish --batch "$batch_id" --verify-readback --shadow-directory "$(dirname "$JOBS_DB")/shadow"
bin/jobs-rec view
```

Start the dashboard with its normal `npm run build` and `npm start`. The local server binds loopback. Run now requires an owner-bound `JOBS_SNAPSHOT`. At a terminal, a supervisor without an input file or this variable collects a fresh 60-day Desktop Jobs snapshot. Private output and evidence belong outside web assets and Git.

## Source contracts

Snapshot and projection JSON use integer version 1. Events carry a content hash, kind and typed data. Opportunity IDs prefer an exact ATS, normalized board and case-preserved requisition. An ambiguous canonical URL stays in review. Source observations survive later decisions. Per-role stage, next owner, closure reason and evidence timeline are separate fields. Date-only Desktop observations retain day precision. A local confirmed submission requires a retained PNG/JPEG confirmation or positive text receipt and its digest. An unconfirmed submission remains outside that cohort. On read, historical Covered observations older than 24 hours are shown as Stale. Legacy missing detailed LinkedIn scopes are shown as Unknown, not fabricated observations. Any incomplete current coverage suppresses the served advancement rate while retained cohort counts, original batch and audit remain unchanged. See [coverage freshness acceptance](verification/coverage-freshness-scenarios.md).

Communications carry account-scoped provider IDs, classification, direction, observation time and an original link. Gmail receipts can bind to a Desktop application using the exact thread ID and matching receipt subject fingerprint. Search terms and company names alone cannot bind a role. An owner can preview and save a match, split, pause or closure correction. Corrections and receipts are immutable. A correction creates a new local edition.

* `--source FILE` reads a versioned source recording instead of the Desktop CSV/ledger. See [the fictional example](../tests/fixtures/jobs-source.json).
* `--metadata FILE` adds an owner-authorized metadata export. Include version, owner (the exact authenticated dashboard principal), since, until, account bindings, communications and coverage. The same owner-bound export can be supplied as `JOBS_METADATA` to a supervisor collecting a fresh 60-day snapshot. An owner/range mismatch or overlapping collector fails closed before publication; refresh the file atomically for the current date range. Do not reuse another account’s export or add a second collector for the same account. The importer selects typed fields. It discards message bodies, drafts, unrelated items and security notifications. Record each source's sub-scope, page cursor and last success. Dates are inclusive.
  LinkedIn metadata exports may record `Focused`, `Other`, `InMail`, `Archive`, `Outgoing` and `Company inbox` separately. Keep `Inbox` as the legacy aggregate scope. If absent, it is derived as Partial when either Focused or Other has a successful page observation; it sums those disjoint page counts and never infers Covered. Do not total the aggregate and its component pages together. A visible-list review is Partial (including an apparently empty company inbox), and an unexposed outgoing folder remains Unknown. Missing detailed scopes in new snapshots are Offline, and older snapshots remain readable but cannot establish complete LinkedIn coverage. The owner and date-range checks bind the local export to its intended dashboard; they do not independently authenticate the source browser or its account. Do not export observed message bodies, names, cookies, or unverified IDs.
* `--google-config FILE` uses Google GET requests. Bind each account name to its exact email, the name of an environment variable containing its read token, and an explicit list of recruiting contact addresses. The worker verifies the account through the provider before reading. Gmail uses message metadata and subject headers. Calendar requests event metadata. Gmail search needs the Gmail readonly scope. Calendar needs a read scope. A contact-limited query is Partial even after its last page.
* `--provider-pages FILE` replays recorded Google API pages through that same reader. The recording binds its date range and accounts, and keys HTTP status and response by account, scope, provider path and incoming page cursor. A quota response retains prior pages, the retry cursor and throttle time. Other missing sources stay visible.
* `--linkedin-config FILE` enables passive inspection of existing message-list pages in an explicitly configured loopback Chromium CDP session. Supply `endpoint`, `member_slug` and `recruiting_threads`. A thread mapping contains its verified provider message ID, timestamp, direction and optional posting URLs. Without a matching signed-in identity and existing scope, coverage stays Offline. Visible rows alone establish partial coverage.
* The Claude observer reads bounded transcript tails for the configured jobs directory. It emits observation state and timestamp only. `JOBS_CLAUDE_DIR` selects this local source.

```json
{
  "Personal Gmail": {
    "email": "owner@example.test",
    "token_env": "JOBS_PERSONAL_READ_TOKEN",
    "recruiter_addresses": ["talent@example.test"]
  }
}
```

Codex handles ambiguous feature groups using `exec --ignore-user-config --ignore-rules --ephemeral --sandbox read-only --json --output-schema … -o …`. The worker disables shell, apps, plugins, hooks, browser, multi-agent and image tools. The prompt contains enumerated direction, candidate count and observed signal types. CLI stdout and raw model transcripts stay outside the stored evidence. The typed response is advisory. Failed model access produces owner review with unavailable assistance. Set `JOBS_CODEX` to a compatible executable and `JOBS_CODEX_MODEL` to its available model. Dry-run output is deterministic. Use `--advice-output FILE` for model judgments, which can vary.

A fenced SQLite transaction commits each event and checkpoint together. Worker signals are cooperative commands in SQLite. Interrupted units can replay safely. Publication compares the previous local baseline and reads the complete content-addressed batch, including unchanged records. An unreadable or conflicting destination retains the prior verified view. The dashboard continues to label local publication **staged**.

## Gate C operator checklist

1. Compare the private staged snapshot and source gaps to the owner-approved baseline. Record discrepancies in review. Check the owner, anonymous and second-principal results using the actual deployed authentication adapter.
2. Run `bin/jobs-rec publish --batch "$batch_id" --verify-readback --shadow-directory "$shadow_dir"`. Check the full record counts, unchanged count and `shadow verified` receipt.
3. Live dashboard publication requires a supported Jobs-specific writer on the target, explicit owner authorization, a version and baseline match, and full destination readback. The currently supplied transport supports local staging only. There is no live-enable command for this build. Keep the deployed overview until the target writer returns a verified receipt and the owner approves cutover.
4. After separate schedule approval, the commands below install the owner LaunchAgent. It runs once per hour on weekdays from 09:00 through 17:00 in the Mac's local timezone. The renderer emits configuration only. A scheduled run collects fresh input. Set `JOBS_METADATA` to an approved, refreshed owner-bound metadata export for sources such as LinkedIn when available. Without the export, LinkedIn remains Offline; this does not automate browser collection. Supply `JOBS_GOOGLE_CONFIG` and an approved source of read credentials for that process if required. The renderer excludes credentials.

```sh
agent="$HOME/Library/LaunchAgents/local.dots-dash.jobs-reconcile.plist"
mkdir -p "$HOME/Library/LaunchAgents"
bin/jobs-rec-launchd --render > "$agent"
plutil -lint "$agent"
launchctl bootstrap "gui/$(id -u)" "$agent"
launchctl print "gui/$(id -u)/local.dots-dash.jobs-reconcile"
```

To remove that schedule after activation, run `launchctl bootout "gui/$(id -u)/local.dots-dash.jobs-reconcile"` and remove the generated plist before the next login. Existing Claude sessions have separate ownership.

## What counts as a live verification

Keep the snapshot result, publication receipt, and source coverage separate.
The local worker and a separately hosted Jobs writer may implement different
projection contracts; a passing local receipt does not establish compatibility.
See [hosted parity boundaries and acceptance](JOBS_HOSTED_PARITY.md) for
the independent transport and schema evidence requirements.

| Evidence | What it proves | What it does not prove |
|---|---|---|
| Two reconciliations match and local shadow readback passes | The exact local projection can be reproduced and read back | A hosted write, source completeness, or a recent vacancy status |
| An owner-authenticated synthetic round trip returns the expected byte count and digest, without advancing the head | The hosted transport worked for that test under the verified owner | Real data was written, an unattended worker is authorized, or UI controls are connected |
| The Jobs-specific writer verifies the candidate and the exact preceding inventory | The named revision reached its authorized destination without dropping prior records | The authenticated browser displays that revision or its coverage is complete |
| A fresh owner browser read shows the new revision plus selected changed and unchanged records; a separate non-owner check is denied | The intended data is visible to the owner and the tested access boundary held | The worker will renew on schedule or that unavailable sources were reconciled |

Before shipping, pin the actual deployed schema and previous verified batch.
Compare additions, changes, removals, and the full unchanged inventory; stop on
a baseline mismatch, unknown previous inventory, or an unreviewed removal. A
correctly verified Desktop-only candidate must leave uncovered correspondence
scopes unknown and must not turn missing coverage into zero replies or an
advancement percentage. A legacy writer, raw service credential, or direct
database write is not a substitute for the supported Jobs transport. Keep the
schedule off until its independent unattended acceptance passes.

For a browser failure, capture the affected view, viewport, same-origin
response statuses, and console errors without including real recruiting data.
Distinguish a heading rendered before its stylesheet from a failed data fetch.
Wait for the actual computed theme before measuring contrast and hit targets;
do not retry authorization failures or count a later clean run as proof that
an intermittent failure is fixed.

## Acceptance

```sh
npm run typecheck && npm run build && npm test
python3 -m unittest discover -s python/jobs_rec -v
```

Use a Python interpreter with Playwright and its Chromium binary for the second command. The suite starts private temporary databases and the actual loopback server. It exercises both wrong and anonymous sessions, real control receipts, quota recordings, a failed and an uncertain shadow write, checkpoint recovery, three viewport sizes, computed text contrast, touch targets, correction preview/save and overview rollback.
