# ADR-003: SSH-tunnel-first transport with an authenticated localhost proxy

Status: accepted (2026-12-28)

## Context
The remote inference port must never be public-without-auth (Ollama has no
auth; exposed instances are mass-scanned). Options: public HTTPS endpoint
(certs, domain, rate limits — heavy for a single-user tool), VPN/mesh,
direct engine `--api-key` exposure, SSH tunnel, localhost reverse proxy.

## Decision
Engines always bind `127.0.0.1` on the remote. The supported paths are:
1. `cloudai tunnel` — `ssh -L` (key auth, argv-built, validated).
2. `cloudai proxy` — localhost reverse proxy in front of the tunnel:
   agents present a local token; the proxy injects the upstream engine key
   from its own environment. Non-localhost binds are refused without an
   explicit `--i-understand-exposure` acknowledgement.

## Consequences
+ Zero public inference surface by default; works on any SSH-reachable VM
  (RunPod/Vast/hyperscaler alike); agent configs never hold the powerful key.
+ Proxy gives one stable localhost URL for many agents and hides tunnel
  restarts/port changes.
− Tunnel is a foreground process to babysit (documented); always-on needs
  systemd/launchd/service supervision — future work, noted in status doc.
− Public multi-user exposure remains deliberately out of scope.
