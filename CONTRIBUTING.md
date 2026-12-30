# Contributing to CloudForge (CloudAI Launcher)

Thanks for helping make remote-GPU coding agents accessible. This project is
**Python ≥ 3.10, standard-library only at runtime** — that constraint is
deliberate (see `docs/ADR-001-python-stdlib-cli.md`). Optional extras exist
(PyYAML, keyring, Rich, Typer) but core code must not hard-depend on them.

## Dev setup

```bash
git clone https://github.com/mishraxram/Cloudforge-.git
cd Cloudforge-
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python3 -m pytest tests -q                            # must be green before you PR
python3 -m ruff check src tests scripts               # lint baseline
```

Installer logic lives in `scripts/bootstrap.py`; test it with
`python3 -m pytest tests/test_installer.py -q`, and avoid network calls in new
tests.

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

## Branch & merging workflow

`main` is **protected**: nobody pushes to it directly. Code lands there only
through a **pull request whose CI is green** (the `all-green` gate job must
pass — it requires every test-matrix leg, the quality job (lint, syntax,
build, Twine, wheel smoke) and the installer-smoke job).

```text
feature/fix branches ──PR──▶ development ──release PR──▶ main (protected)
        (off development)      (integration)               (tags/releases)
```

1. Branch off `development`: `git checkout development && git pull && git checkout -b feature/my-thing`
2. Work there; push and open a PR **into `development`**.
3. CI runs on every push/PR. Fix failures *on the feature branch* — never
   commit fixes directly to `development` or `main` to make CI pass.
4. When `development` is release-ready, open a **release PR
   `development → main`**. `main` additionally requires the branch to be
   up to date with the PR's base (strict status checks), so merge `main`
   into `development` first if GitHub asks.
5. After merging to `main`, tag releases as `vX.Y.Z` (the release workflow
   builds and publishes them).

**One-time setup** (maintainer, needs admin `gh` auth):

```bash
bash scripts/setup_protection.sh   # creates `development`, protects `main`
```

Equivalent manual path: repo **Settings → Branches → Add rule** for `main`
with *Require a pull request before merging*, *Require status checks
(all-green, strict)*, *Require branches to be up to date*, and force-push /
deletion disabled. `enforce_admins` is left off so the owner keeps an
emergency bypass — use it only for genuine emergencies, and follow up with
a normal PR.

## Pull requests

- One logical change per PR; describe what you verified (commands + output).
- New behaviour ⇒ new test. Bug fix ⇒ regression test that fails without it.
- Keep the suite green on your machine; CI also runs Windows/macOS.
- Update `CHANGELOG.md` under *Unreleased*.

## Reporting bugs / security issues

Use the issue templates. For **security vulnerabilities**, do **not** open a
public issue — see `SECURITY.md`.
