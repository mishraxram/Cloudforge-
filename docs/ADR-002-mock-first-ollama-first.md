# ADR-002: Mock-first development; Ollama-first remote, vLLM for scale

Status: accepted (2026-12-28)

## Context
No cloud credentials, GPU, or paid budget were available during development,
and the spec forbids faking deployment success. Yet the laptop-side workflow
(provider selection → fit/cost checks → secure endpoint → agent config →
probes) must be real and testable.

## Decision
- Ship a **mock provider** (persisted local state, guard-identical safety
  path incl. paid/budget checks) and a **mock inference server**
  (Chat Completions + Responses + Anthropic Messages minimal surfaces,
  optional bearer auth). The 38-test suite exercises the full chain
  agent-config → proxy → mock engine offline.
- First real providers: **RunPod + Vast.ai REST APIs** (live catalog/search,
  guarded creation). Hyperscalers: guided adapters (research showed trial
  GPU blocks + zero-quota starts make honest auto-provisioning impossible
  without per-account setup).
- Default remote engine: **Ollama** (simplest reliable headless story);
  **vLLM** when concurrency/tool-parser needs justify it; llama.cpp for
  CPU/ARM; SGLang available; **LM Studio experimental** (llmster headless
  exists since 0.4.x but JIT/model-listing semantics are server-hostile).

## Consequences
+ Everything testable today is tested; real-cloud paths share the same
  interfaces/guards and surface provider errors verbatim.
+ Users can `serve-mock` + `init --provider mock` in two minutes.
− Mock success must never be reported as cloud success — README/status/MVP
  wording labels MOCK everywhere; real E2E remains an explicit user step.
− RunPod start/stop endpoint shapes are the least-documented surface; the
  adapter surfaces API errors instead of inventing success.
