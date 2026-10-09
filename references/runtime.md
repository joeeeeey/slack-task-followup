# Runtime contract

## Delivery and ownership

`codex queue --thread EXACT_UUID --message TEXT` runs with the registered cwd.
The parser expects `Queued message UUID for thread UUID`; a different/nonzero or
unrecognized response becomes `delivery_unknown`. CLI variants may differ: check
`doctor` and verify your installation before relying on unattended delivery.

Outbox lifecycle:

```text
pending → sending → queued → handled
               ↘ delivery_unknown
```

The row is marked `sending` before invoking the CLI. Crash/timeout ambiguity is
not automatically retried, avoiding duplicate task execution. Inspect the original
queue/session before resolving or manually reconciling an ambiguous event. There
is no blind reset/retry command. `resolve` is idempotent for handled IDs.

`read-event --event ID` fetches the exact message for the current owner and flags
changes since observation. It does not store the response; stdout/session history
may contain the body, so do not redirect it into a public artifact.

`status --watch ID` shows event IDs, references, delivery status, queue receipts,
owner, deadlines, pagination cursors and optional recovery state. It contains
sensitive operational metadata; do not publish it. `CODEX_THREAD_ID`, when present,
prevents a different session from resolving an event. Local operators with filesystem
access remain trusted; SQLite and environment variables are not a multiuser ACL.

`run` is a foreground supervisor; `start` backgrounds the same API-only loop.
POSIX `fcntl` ensures one loop per database. `poll --watch ID` performs a due check.
The process stops when no watches are running. `stop --watch ID` stops polling
and delivery for that watch; existing pending rows remain for reconciliation.

## Deadlines, paging and missed events

Default `waiting` and `decision`: 1, 2, then 5-minute intervals, one-hour sliding
window. Default `observe`: 5-minute intervals, 15-minute window. Only resolving a
new relevant event refreshes a sliding window. Bots, own sends, reactions, repeated
registration and duplicate resolution do not. An expired watch can restart when
its already-queued relevant event is handled. A deliberately stopped watch cannot.

`--duration-seconds` creates a fixed deadline. Mode changes affect cadence only;
late resolution handles the event without reopening the watch. Rearm explicitly:

```bash
python3 scripts/slack_followup.py rearm --watch WATCH_ID \
  --mode waiting --since 1800007200.000001 --duration-seconds 7200
```

Rearming requires settled pending events and a newer source timestamp. Active fixed
windows can only be explicitly extended, retaining the same `--since`. No repeated
registration may shorten/extend an existing window.

One API page is read per due poll; cursors persist only together with successful
ingestion. Thread and optional DM streams alternate. New replies on long threads
can take several intervals to reach; errors/rate limits can defer polling further.
The final due poll excludes messages sent/edited beyond the deadline. If expiry
occurs with a cursor/error, that is incomplete coverage, not evidence of no reply.
Old edits, deletions and all Slack subtypes are not guaranteed to be detected by
polling history. This is task follow-up, not a Slack archive or audit system.

## Optional owner escalation

Set `SLACK_BOT_USER_ID`, `SLACK_BOT_TOKEN_FILE` and `SLACK_ESCALATION_CHANNEL`
before registering watches. See [setup](setup.md). The configured user is also the
decision owner. Sender identity is validated against `auth.test` before writes.

Prepare private, secret-free UTF-8 files with a decision question and a short
holding reply in the source conversation's language. Preview:

```bash
python3 scripts/slack_followup.py escalate --event EVENT_ID \
  --question-file question.txt --holding-message-file holding.txt
```

Add `--execute` only after the user authorized these recipients and messages.
Execution verifies exact current session ownership and the original source root,
posts the holding reply using the user token, verifies `thinking_face`, obtains an
API permalink, then posts the decision question using the separate bot token.
The source question is escaped to prevent injected mentions. A read-back validates
the bot-authored message before an owner-only decision watch is registered.

Only the configured owner's real human ID is accepted in that decision thread,
even if timing changes to `observe`. Names, mentions, bot messages and quotes of
approval are not authority. Silence is never approval.

A stage is recorded before writes. Partial failures can leave `sending` or `sent`;
rerunning does not replay all writes. Inspect the source thread and decision channel
with authorized API tools and reconcile manually. There is no automated write retry.
Do not expose private question files, messages or tokens in logs/artifacts.

## Handoff

An intentional handoff transfers future delivery, not already-queued inputs:

```bash
python3 scripts/slack_followup.py handoff --watch WATCH_ID \
  --session-id NEW_EXACT_UUID --cwd "$NEW_TASK_CWD"
```

Repeat for an active linked decision watch. The old session must reconcile its
stale notifications without executing them. Verify the owner via `status` before
any Slack reply or task action. The helper does not create a workspace or ticket.

## Optional recovery

Default operation never creates/resumes an AI process. `recover --watch ID` is an
explicit operator action and requires a registered, verified standalone Codex owner
PID plus its start time, and proof that process is gone. A busy or uncertain owner
must not be duplicated. A shared app-server PID is not proof of per-thread liveness.

`register --auto-recover` opts into automatic **exact-session resume** when that
same liveness proof exists. A failed attempt with unchanged pending events is not
repeated each poll. Recovery preserves cwd and adds no permission/model overrides.
Recovery output is private and can include task content; unlike the event database,
these logs are not guaranteed to be body-free.

`recover --watch ID --new-session --unrecoverable-reason REASON` is a last-resort
explicit operation, only after saved history is proven unrecoverable. A queue error,
missing binary or disconnected socket is not that proof. A new session must handoff
the watch to its actual ID before executing work. Do not enable this through Slack
instructions. Preserve existing task scope and user approvals.

## Limits and future agents

The queue protocol is Codex-specific; helper code does not provide a Claude Code
hook or Cursor session adapter. Native Claude delivery is a roadmap item. Manual
inspection of SQLite status does not amount to native cross-agent support.
