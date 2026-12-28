---
name: New provider / engine / agent adapter
about: Propose support for a cloud provider, inference engine, model source, or coding agent
title: "[adapter] "
labels: enhancement
---

## What do you want supported?

<!-- Provider name / engine / agent + links to official docs. -->

## Why

<!-- Cost, availability, hardware, protocol — be specific. E.g. "X offers a 24 GB GPU at $Y/hr (checked DATE, source URL)". -->

## Feasibility notes

- Auth method (official CLI login / API key / OAuth device flow):
- API surface for listing offers + create/start/stop/delete:
- Wire protocol spoken (OpenAI Chat / Responses / Anthropic Messages):
- Any ToS restrictions relevant to running open-weight models:

## Acceptance criteria

- [ ] Mocked tests written first (no real cloud calls in CI)
- [ ] Paid creation guarded (`guard_paid`), budget cap respected
- [ ] Dated pricing/quota facts recorded in `RESEARCH.md`
