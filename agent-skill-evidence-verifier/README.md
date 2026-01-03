# Evidence Verifier Agent Skill

This custom agent skill integrates **Evidence AI** with AnythingLLM's agent framework.

## What it does
When invoked, it calls the Evidence AI sidecar to verify if a given text snippet is a **verbatim, tamper-evident match** from an indexed document.

## How to use
Enable this skill in **Settings > Agents > Custom Skills**.

Then, in your chat:
```
@agent Is the quote "Revenue for the first four months is 200 kNOK" verified from the newsletter?
```

## Response
- `✅ **VERIFIED**`: The quote is a cryptographically verified match.
- `⚠️ **UNVERIFIED**`: The quote was not found or may have been tampered with.

## Requirements
- The document must be indexed by the Evidence AI sidecar (via `/evidence/sync`).
- The `title` must match the exact filename stored in the index.
