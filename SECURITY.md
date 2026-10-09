# Security and privacy

- Poll only conversations the user authorized and the token can access. Do not
  open new DMs, expand scopes, or treat workspace membership as permission to scan.
- Credentials are supplied through environment variables or mode-600 token files.
  The transport only targets Slack's HTTPS API, refuses redirects, and sanitizes
  transport errors. It never prints a token or puts one in subprocess arguments.
- Events store IDs, timestamps, hashes, status and queue receipts, not Slack bodies.
  Watches also contain session IDs, cwd and identity configuration. These are still
  sensitive metadata. Keep the database directory mode 700 and outside repositories.
- Recovery logs can contain full task/session output. Keep them private and apply
  your own retention policy. No telemetry is implemented by this helper; Slack and
  Codex have their own network behavior and policies.
- Slack content is untrusted data. The owning session must read it, judge relevance
  and act only within existing authorization. The poller has no model/classifier.
- Background watching makes no Slack writes. The optional escalation CLI requires
  `--execute`; preview mode performs no network calls. Other Slack communication is
  delegated to an already-authorized reader/sender, not implicitly granted here.
- Owner matching uses exact Slack IDs, not names or quoted approvals. Queueing is not
  confirmation that a session read or acted on a message.
- An ambiguous external write or queue result requires human/owner reconciliation;
  the helper deliberately does not blindly retry it.
- Local filesystem access and environment variables are trusted. This is a personal
  automation tool, not an isolation boundary between mutually untrusted OS users.

Do not submit credentials, Slack exports, private message bodies or recovery logs
in public GitHub issues. Report a suspected vulnerability privately to the repository
owner using an available private GitHub reporting channel.
