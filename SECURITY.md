# Security policy

## Reporting a vulnerability

This is a private plugin. Report issues privately to its owner (Alfiano Serath Noctevyr) or open a
private vulnerability advisory on the `iiann-dev/wa-voice` repository
([private advisory form](https://github.com/iiann-dev/wa-voice/security/advisories/new)). Do not
open a public issue.

Useful reports include the version, what an attacker can do, and steps to reproduce.

## In scope

- Anyone other than the owner getting the bot to place a call, run a Hermes tool, or act with the
  owner's session (including through prompt injection during a call).
- The sidecar's loopback API or its bearer token being reachable or guessable.
- Leaks of the WhatsApp session, API keys or call transcripts.
- Build output that does not match the committed sidecar source.

WhatsApp's own terms of service and the reverse-engineered protocol itself (see the README's
Caveats) are out of scope.

## Supported versions

Only the current version of this private copy gets fixes.
