<p align="center"><img src="assets/logo.svg" width="96" height="96" alt="Slack Task Follow-up logo"></p>

<h1 align="center">Slack Task Follow-up</h1>
<p align="center"><strong>Keep working. Let the reply find its way back.</strong></p>
<p align="center">A lightweight Slack watcher for the Codex session that already owns your task.</p>

<p align="center"><a href="https://github.com/joeeeeey/slack-task-followup/actions/workflows/test.yml"><img src="https://github.com/joeeeeey/slack-task-followup/actions/workflows/test.yml/badge.svg" alt="Tests"></a> <img src="https://img.shields.io/badge/Python-3.10%2B-blue" alt="Python 3.10+"> <img src="https://img.shields.io/badge/delivery-Codex%20queue-7357ff" alt="Codex queue delivery"> <a href="LICENSE"><img src="https://img.shields.io/badge/license-MITNC--1.0%20(MIT%20%2B%20NO%20CLAUDE)-mint" alt="MITNC-1.0 (MIT + NO CLAUDE) license"></a></p>

![A reply travels from a scoped Slack thread through a lightweight watcher and durable outbox to the same Codex session, while independent work continues](assets/workflow.svg)

## ✨ What it does

You ask a question in a Slack task thread. Instead of making the agent sit idle,
register a small watch and keep working. When a human replies, the watcher queues
**the message reference** into the exact Codex session that asked. That session
reads the reply, checks relevance, and continues with its existing task context.

- **One task owner.** Exact session UUID and cwd, never “the latest session.”
- **Small, scoped reads.** Watch a specific thread or known DM and expected humans.
- **Durable delivery.** SQLite outbox, deduplication, queue receipts and explicit resolution.
- **Honest deadlines.** Relevant replies renew inactivity windows; silence does not.
  An explicit fixed duration stays fixed.
- **Clear authority.** Optional bot-mediated escalation accepts only the configured
  human owner. A Slack message cannot expand the user's authorization.
- **No model in the poller.** API calls and state transitions only. Message bodies
  are transient; the outbox retains references and hashes.

**Queued ≠ handled.** A receipt confirms enqueueing. The owning session's `resolve`
command confirms processing. Ambiguous deliveries stay visible instead of being retried blindly.

## Agent support

| Agent | Current support |
| --- | --- |
| Codex | Native delivery via `codex queue --thread UUID --message TEXT`; CLI must expose this command. |
| Claude Code | Native delivery **not implemented**. Better Claude support is planned. |
| Cursor | Native session delivery **not implemented**. |

This first release deliberately keeps the Codex queue dependency. The Python
watch/state logic is reusable, but installing a skill file in another agent does
not create an event-delivery integration. A future Claude adapter needs an explicit
session binding and a reliable queued/handled acknowledgment contract.

## 🚀 Install

Requires Python 3.10+, **macOS or Linux**, a Slack user token with access to the
thread, and a Codex CLI that supports `queue`. No Python packages or Slack MCP
server are required. Windows is not supported by the current POSIX supervisor.

```bash
npx skills add joeeeeey/slack-task-followup --agent codex
```

Or clone the repository and run its helper directly:

```bash
git clone https://github.com/joeeeeey/slack-task-followup.git
cd slack-task-followup
python3 scripts/slack_followup.py doctor
```

The install command is a GitHub distribution path, not a claim of a skills.sh listing
or native delivery support in every agent.

## Configure once

Set non-secret identity values using your actual Slack IDs:

```bash
export SLACK_TEAM_ID=TEXAMPLE
export SLACK_OWNER_ID=UEXAMPLE
export SLACK_USER_TOKEN_FILE="$HOME/.config/slack-task-followup/user-token"
```

Provision the token file privately using your secret manager, with mode `600`
and a private containing directory. Do not put tokens in shell arguments or commits.
`SLACK_USER_TOKEN` is also supported for environments with managed secret injection.

```bash
python3 scripts/slack_followup.py doctor --live
```

The live check calls only `auth.test` and refuses a different team/user or a bot
masquerading as the configured human. See [setup and scopes](references/setup.md).

## Watch, work, resolve

Ask the installed skill:

> Use $slack-task-followup to watch this Slack thread for the reviewer’s reply.
> Keep working on the tests in this session. Stop after two hours.

Or register from the skill directory. The IDs below are synthetic:

```bash
python3 scripts/slack_followup.py register \
  --session-id "$CODEX_THREAD_ID" --cwd "$TASK_CWD" \
  --channel CEXAMPLE --thread-ts 1800000000.000001 \
  --peer UEXAMPLE --since 1800000000.000001 \
  --mode waiting --duration-seconds 7200 --start

python3 scripts/slack_followup.py status --watch WATCH_ID
python3 scripts/slack_followup.py read-event --event EVENT_ID
python3 scripts/slack_followup.py resolve --event EVENT_ID --disposition observe
python3 scripts/slack_followup.py stop --watch WATCH_ID
```

Set `TASK_CWD` to the owning task's absolute directory. Run registration from the
actual owner session; do not guess a session ID. A queued event carries exact
references, not the reply body. `read-event` fetches the exact message for the owner
without storing it. It flags edits since observation. Keep this output private.
The helper itself is not a general Slack client.

| Mode | Poll cadence | Default inactivity window |
| --- | --- | --- |
| Waiting for an answer | 1 → 2 → 5 → 5… minutes | 1 hour |
| Observing after an update | Every 5 minutes | 15 minutes |
| Waiting for an owner decision | 1 → 2 → 5 → 5… minutes | Independent 1 hour |

Fixed durations override inactivity renewal. Pagination takes one API page per
due poll, and Slack's `Retry-After` can defer checks. These are polling targets,
not real-time delivery guarantees. [Runtime details →](references/runtime.md)

## 🧭 Optional decision escalation

Configure a separate Slack bot identity and escalation channel. The CLI previews
its actions first; add `--execute` only when the user has authorized those messages.
The source holding reply uses the human token; the decision request uses the bot.
No custom workspace emoji or hardcoded person/channel is required.

[Escalation, recovery and handoff →](references/runtime.md)

## Validation and limits

The offline suite covers deadlines, duplicate/edit handling, owner identity filters,
queue ambiguity, session recovery guards, workspace identity binding, pagination,
rate limits, token handling and dry-run escalation. Tests use synthetic fixtures and
mocked transports; they send no Slack messages and start no real agents.

```bash
python3 -m unittest discover -s tests -v
```

Local validation confirmed that Codex CLI 0.161.0 exposes `queue`. **This release has
not been tested end-to-end against a live Slack workspace or a live queued task.**
Your Slack app scopes, channel access and Codex frontend must be verified locally.
[Privacy and trust boundaries →](SECURITY.md)

## Roadmap

- [ ] Better Claude Code support: a tested delivery adapter with exact session ownership.
- [ ] A shared delivery contract across agent runtimes, including acknowledgment semantics.
- [ ] More live integration coverage across Codex frontends.

These are plans, not shipped features or promised dates.

## Design and license

Logo and workflow SVG authored with **Claude Sonnet 5.5**, then rendered and checked
in Chromium, including reduced motion and small-logo sizes. The original mark is
independent of Slack's official brand. [Design notes](assets/notes.md).

[MITNC-1.0 (MIT + NO CLAUDE)](LICENSE) © 2026 Joey Jiang. Independent community project; not affiliated with or endorsed
by Slack, OpenAI, Anthropic or Cursor.
