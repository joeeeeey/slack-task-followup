# Setup and Slack scopes

The helper uses Python's standard library and HTTPS requests to `slack.com/api`.
No adjacent installed skill, company token path, browser cookies or MCP is required.

## Identity configuration

| Variable | Meaning |
| --- | --- |
| `SLACK_TEAM_ID` | Expected Slack workspace ID; required for registration/network access. |
| `SLACK_OWNER_ID` | Human owner ID and expected user-token identity; required. |
| `SLACK_USER_TOKEN` or `SLACK_USER_TOKEN_FILE` | User token; environment value wins. File must be mode 600. |
| `SLACK_BOT_USER_ID` | Optional bot **user** ID, from bot `auth.test.user_id`, not its `B…` bot_id. |
| `SLACK_BOT_TOKEN` or `SLACK_BOT_TOKEN_FILE` | Separate bot token; only needed for escalation. |
| `SLACK_ESCALATION_CHANNEL` | Optional exact channel for owner decision threads. |
| `XDG_DATA_HOME` | Non-secret private state root; default `~/.local/share`. |

Provision token files out-of-band; do not paste credentials into model prompts.
Never commit token files, SQLite state or recovery logs. Use private (700) containing
directories. Token files must be regular files with exactly 600 permissions.

A watch binds to the complete configured identity tuple. Changing team, owner, bot
or escalation channel while reusing a database fails closed. Stop old watches and
use a separate `--db` in a private directory for another identity/configuration.

Run `doctor` for local capabilities; `doctor --live` adds read-only `auth.test`.
The background process inherits the environment at `start`; changing your shell
later does not update an already-running supervisor.

## Scopes and access

For channel-thread replies, Slack documents user-token history scopes appropriate
to the conversation (`channels:history` or `groups:history`). DM observation needs
`im:history`; group DMs may need `mpim:history`. Access and method support depend on
token type and conversation membership; a bot token is not a drop-in replacement
for a human token on channel `conversations.replies`.

The watcher does not discover channel IDs, list users, open DMs or request scopes.
Obtain exact IDs through your existing authorized Slack tooling.

Optional escalation additionally needs user `chat:write`, `reactions:write`,
`reactions:read`, and access for `chat.getPermalink`. The bot needs `chat:write`
and membership in the configured decision channel. Read-back uses the user token.
Missing scopes are errors to report, not permission to expand OAuth grants.

## Rate limits

Slack currently applies stricter `conversations.history` / `conversations.replies`
limits to some commercially distributed non-Marketplace apps: 1 request/minute
and up to 15 objects per page. Marketplace and internal customer-built apps have
different limits. Verify your app's classification in the current Slack docs.

This helper requests 15 objects and persists the cursor after each successfully
ingested page. It alternates source-thread/DM streams, at one page per due poll.
A 429 establishes a conservative cooldown shared by all watches in that database.
The next page resumes after `Retry-After`; completed pages and queued events remain.
Large threads may need multiple polling intervals. Expiry may leave unread pages;
inspect `scan_cursors` and `last_error` rather than claiming complete coverage.

## References checked 2026-10-09

- https://docs.slack.dev/reference/methods/auth.test/
- https://docs.slack.dev/reference/methods/conversations.replies/
- https://docs.slack.dev/apis/web-api/rate-limits/
- Local `codex queue --help` with CLI 0.161.0: exact `--thread` and `--message` options.

The helper has not been validated with live provider credentials for this release.
