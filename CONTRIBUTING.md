# Contributing to CloudForge (CloudAI Launcher)

Thanks for helping make remote-GPU coding agents accessible. This project is
**Python ≥ 3.10, standard-library only at runtime** — that constraint is
deliberate (see `docs/ADR-001-python-stdlib-cli.md`). Optional extras exist
(PyYAML, keyring) but core code must not hard-depend on them.

## Dev setup

```bash
git clone https://github.com/mishraxram/Cloudforge-.git
cd Cloudforge-
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python3 -m pytest tests -q                            # must be green before you PR
```

## Ground rules (these are enforced by tests)

1. **No real cloud calls in tests.** Provider/engine logic is tested against
   the mock provider + mock inference server. If you add a provider, add a
   mocked test alongside it.
2. **Never provision without explicit opt-in.** Any code path that creates
   paid resources must go through `CloudProvider.guard_paid(...)`.
3. **Remote scripts bind `127.0.0.1` only.** Public exposure is via SSH
   tunnel or the authenticated proxy — never by opening an engine port.
4. **No literal secrets in generated configs.** Agent adapters write
   `{env:ASTRA_CLOUD_API_KEY}`-style references and back up files before
   merging. Never overwrite a user's agent config without a backup.
5. **Honest status.** Don't mark something working unless a test or a real
   run proved it. Update `IMPLEMENTATION_STATUS.md` with evidence.
6. **Prices/quotas are dated claims.** If you change pricing copy, cite the
   source + date in `RESEARCH.md` (we re-check provider facts regularly).

## Adding a provider / engine / agent

Each adapter is a small class behind a documented interface:

- Provider: subclass `providers.base.CloudProvider` (`auth_instructions`,
  `is_authenticated`, `list_offers`, `provision`, lifecycle). Register in
  `providers/__init__.py`.
- Engine: subclass `engines.base.InferenceEngine` (install commands + serve
  command with localhost bind). Register in `engines/adapters.py`.
- Agent: subclass `agents.base.CodingAgent` (config path discovery, merge
  with backup, protocol declaration). Register in `agents/__init__.py`.

Match the style of neighbouring adapters; every new adapter needs a test.

## Pull requests

- One logical change per PR; describe what you verified (commands + output).
- New behaviour ⇒ new test. Bug fix ⇒ regression test that fails without it.
- Keep the suite green on your machine; CI also runs Windows/macOS.
- Update `CHANGELOG.md` under *Unreleased*.

## Reporting bugs / security issues

Use the issue templates. For **security vulnerabilities**, do **not** open a
public issue — see `SECURITY.md`.
