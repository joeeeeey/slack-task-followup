# Asset notes

- `logo*.svg`: 128x128, identical geometry. A speech bubble holds a return-loop arrow around a center anchor dot. It is an independent mark, not derived from any chat product's logo. Variants: color (violet/coral/mint), mono (black/white), dark (for dark backgrounds).
- `workflow.svg`: 960x560, 9 s CSS-only loop. Headline: "Keep working while the reply finds its way back".
  - Work lane: ask in exact thread, keep working (progress bar keeps moving), read reply, resolve and continue.
  - Reply path: thread, poller, outbox (refs/hashes only), Codex queue, back to the same session.
  - Queued (yellow) and Handled (mint) are separate chips; the owner must read before Handled lights.
  - All labels are visible in the static frame; with `prefers-reduced-motion` animation stops and transient effects (signal dots, highlights, chip fills) are hidden.
- Shown as "Illustrative workflow". It makes no claim of live results. Claude native queue support is described as roadmap only.
- Omitted for focus: owner-only decision escalation.
