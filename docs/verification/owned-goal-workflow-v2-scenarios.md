# Fixed synthetic goal workflow v2: acceptance before implementation

The existing v1 journey verifies only the import/evidence-navigation checks. An
explicit request for v2 must not silently run v1. Baseline reproduction: a real
owned browser requested `isolated_browser_goal_workflow_v2` at 3085c17 and
received a completed v1 pass; assertion failed, resources closed.

Keep v1 default and receipts immutable. V2 is a second host-allowlisted workflow,
not arbitrary commands, product verification or a new HTTP execution endpoint.
Bind the fixture bytes, exact fixed goal and requirement revision, target review
ID/version and code revision. The goal is the historical-assessment context
fixture only.

1. Repeat the seven v1 checks, including unchanged historical review.
2. From the target acceptance-gap remediation, open the goal, verify focus, and
   return to the same remediation. Open its verification form, enter a clearly
   synthetic owner report, save through the real UI and verify one persisted
   owner-reported observation and the unchanged assessment text/draft status.
3. Return from verification to the same remediation, reload, and read the exact
   two saved reviews back. No checklist runs or independent product acceptance
   arise from an owner report. The original historical review remains unchanged.
4. Read the actual coordinator receipt through the read-only owner API. Show
   named v2 results separately from v1, synthetic goal scope, exact version and
   digests. Missing, interrupted or unbound records must not imply success.
   A different selected review/version, or stale/unmeasurable inputs, cannot
   claim current goal verification. No changes to viewer records on read.
5. Verify repeat collection/no duplicate dispatch, v1 compatibility, wrong
   owner rejection, browser closure, existing test suite and build. No new unit
   test files, mocks, production access, or publication of runtime data.
