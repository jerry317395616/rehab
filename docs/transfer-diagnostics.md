# Long-term transfer range diagnostics

Document state 04-04-03 now has a read-only, row-level operational report before
an immutable transfer request exists. Patient, visit, episode, source order,
project, original therapist, date range and caller authorization remain mandatory
for the entire scope. A failure of these boundaries denies the whole report.

Within an authorized scope, closed/native-linked/executed tasks, batch overlap,
pending handoffs, receiver access and existing scheduling constraints appear per
task. Reasons use static public messages; hidden conflicting patient/task IDs and
native appointment IDs are never returned. Scheduling may report the first
remaining scheduling constraint per row; a successful recheck is required after
each correction. Database contention still fails the transaction.

A blocked report has no preview token. Request creation and personal acceptance
retain all strict checks, exact frozen membership and transaction boundaries.
Passing rows cannot be silently submitted as a smaller batch. A passing preview
does not reserve capacity or authorize execution, signatures or charges.

Per-row actions focus the receiver, open the existing schedule/task editor, or
return to the private handoff queue. The schedule provides a return link bound to
the current actor and selected task. In-memory form recovery is scoped to the
actor and original clinical context; returning reloads authoritative facts and
discards the old preview. There is no automatic reschedule or clinical mutation.

Implementation, page loaders, assets, endpoints and tests belong to the rehab
app. No framework, healthcare or ERP source files are modified.

Local checks: full Python suite, transfer workspace browser tests at 390/1440/1920
pixels, schedule navigation tests, blocked submission and late-response tests.
Real-site API/browser and production release evidence is recorded in the
deployment operations workspace and the v3 progress ledger.
