# Local worker and hosted projection parity boundary

The local Jobs workspace and the independently hosted private Jobs Site share a
product goal, **not a storage or publication implementation**. The local
workspace in this branch uses Python reconciliation, Node/SQLite routes,
a local shadow outbox, and a loopback browser acceptance harness. The hosted
prototype uses a TypeScript Worker, native authenticated sealed commands and
D1, with an independently versioned projection. Do not copy a hosted schema,
receipt, provider-specific proof object, or migration into this branch without
an explicit adapter and both sides' acceptance checks.

## Reusable rules

- Preserve immutable source evidence and opportunity identities. A role can
  leave a derived decision queue after independently verified closure without
  implying deletion of its historical evidence. A proposed calendar hold must
  not disappear or become a confirmed interview by changing a display list.
  Reject any unexplained source-record removal.
- Verify that an entire candidate reconstructs from its evidence and exact
  predecessor, not merely that it has a valid shape or a signed digest.
  Preserve provider/account provenance, exact IDs and scope attestations.
  Distinguish source observations from unsupported historical records.
- Keep freshness separate from completeness and conversion. An unavailable or
  stale scope is not an empty scope; suppress an advancement percentage rather
  than inventing a denominator or treating missing replies as zero.
- A provider-specific public identifier is not an internal requisition ID.
  A new provider needs exact canonical identity, source proof and strict
  positive/negative tests before it can be admitted; never relax an existing
  provider enum to accept otherwise unverified records.
- Preserve owner corrections and control intents. A migration must refuse
  promotion if an existing correction/intent or nonterminal worker state would
  be lost. Disabling a feature flag after promotion must not silently restore
  a stale writer. Keep historical reads available without reactivating controls.

## Evidence limits

An independently staged hosted semantic acceptance exercised a **synthetic**
3,000-opportunity/8,000-evidence/2,000-thread corpus through the real isolated
Worker/D1 harness: 191 bounded shards, maximum observed signed request about
190 KB, canonical reconstruction in 382 paged queries, and largest observed
canonical page about 130 KB. A separate synthetic pre-migration read-only
canary exercised 386 D1 SELECTs on generated records, with no persistent
candidate or head change. These are reproducible **local isolated** observations,
not production capacity, billing plan, CPU, or live native transport proof.
This repository does not implement those hosted native commands or the
hosted sharded schema. It retains its local shadow writer.

Before integrating an actual adapter, verify the exact owner-only deployed
source and old canonical digest; verify hosted runtime limits with a supported
native operation and independently correlated hosted metrics; check schema and
audit before migration; prove canonical, semantically derived, additive
reconciliation with no unexplained historical removals; then verify the exact
new head through a separate authenticated readback and owner browser. Verify
wrong-owner denial and revert paths. If the supported native capability is
missing, keep staged data private and prior live data intact. Never route
around the supported writer or treat local test green as hosted production
success. The local scheduler remains independent and requires its own
unattended acceptance.

See [Jobs Workspace](JOBS_WORKSPACE.md) for current local commands and
[Verification](VERIFICATION.md) for repository-specific checks.
