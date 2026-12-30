# CloudForge Launch Deep Research — 2026-12-30

**Scope:** make `github.com/mishraxram/Cloudforge-` a world-class, launch-ready
open-source repository: trustworthy first impression, reproducible installs on
Linux/macOS/Windows, a green cross-platform CI gate, safe release automation,
and honest positioning against the 2026 landscape.

**Method:** every claim below is either (a) read from an official source on
2026-12-30, (b) measured live from the GitHub API, or (c) a command run against
this tree and recorded in [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md).
Star/fork/issue counts are a point-in-time snapshot and move daily.

**Verdict in one sentence:** CloudForge's *engineering hygiene and trust
surface* are now launch-ready (installers, packaging, lint, tested support
matrix, release pipeline, community files, honest evidence labels), while
*product proof* — a supervised real-cloud session and two maintainer-only
GitHub settings — remains explicitly open and must be announced as such.

---

## 1. Executive summary — the eight findings that mattered

| # | Finding at audit start (`58118a0`, 2026-12-30) | Impact | Resolution in 0.4.0 |
|---|---|---|---|
| 1 | **`main` CI was red.** 11 legs passed, all four `macos-latest` legs were cancelled with zero steps, so `all-green` failed. | A red badge on a fresh public repo is the single loudest "not production-ready" signal. | Matrix rebuilt: 5 Linux legs (3.10–3.14), 2 Windows, 2 macOS (`macos-15`); every job has `timeout-minutes`; installer smoke tests added; `all-green` aggregates tests + quality + installer smoke. |
| 2 | **One-command installers were unverified and Linux-only in practice.** `install.sh`/`install.ps1` were never executed; `install.ps1` had splatting and error-preference bugs. | The README's first instruction is an installer; failure there loses the user in the first 30 seconds. | One shared `scripts/bootstrap.py` for all three OSes; local and `curl\|bash` / `irm\|iex` modes; isolated venv, upgrade-in-place, bounded PATH edits, core fallback. Exercised locally on Linux (both shells' local + remote-path modes); real installer-smoke jobs are configured for Ubuntu, Windows and macOS in CI (first run on push). |
| 3 | **Repository metadata was malformed.** Description contained the prompt artefact `Topics add karo: ...`; 0 topics; no homepage; Wiki on, Discussions off; GitHub's community-profile API reported 85% and no Code of Conduct. | The About panel, topics, and community files are the shop window on GitHub search and social previews. | Metadata is a maintainer-only settings action (see §6); in-repo files fixed: `CODE_OF_CONDUCT.md`, `SUPPORT.md`, `CITATION.cff`, issue template config, `.gitattributes`, rewritten README. |
| 4 | **Packaging metadata lagged the code.** Version 0.3.0; no project URLs/classifiers/keywords; MIT was expressed via a deprecated table; no Python 3.14 classifier; release assets lacked checksums or a smoke test. | `pip`/PyPI/GitHub release consumers see a half-finished package; metadata breaks on future setuptools/PEP 639. | `0.4.0`, PEP 639 SPDX `license = "MIT"`, `license-files`, URLs, classifiers for 3.10–3.14, dev extras pinned in CI, release workflow verifies tag↔version, runs Twine, installs the built wheel, runs both CLIs, emits `SHA256SUMS`. |
| 5 | **No practical lint/quality baseline.** Zero lint config; no static gate. | Small dead imports/semicolons and semicolon-packed statements accumulate into review noise. | Ruff (`E4,E7,E9,F,I`, target py310) added to `dev` extras and CI; 44 auto-fixes + 36 manual fixes; Python/Bash/PowerShell syntax checks in CI. |
| 6 | **README contained stale or unverifiable claims** (old counts, old version, wrong agent label, PyPI wording that implied availability, pinned-install env syntax in the wrong position). | Overclaiming is a trust bug — especially for a project whose main differentiator is honesty about what works. | README rewritten around a verified-vs-pending table, accurate 313-test count, correct install forms, honest PyPI/PyPI-pending wording, dated model catalog, links to the evidence docs. |
| 7 | **Documentation status drifted** (`IMPLEMENTATION_STATUS.md` dated 2026-12-28 / 0.3.0; traceability still said installer "never executed"; CHANGELOG had no 0.4.0). | Contributors and evaluators read these files to decide whether to trust the repo. | Added the 0.4.0 evidence section, updated traceability rows, wrote `[0.4.0]` changelog; historical entries left intact. |
| 8 | **Real-cloud E2E is still not demonstrated.** RunPod/Vast.ai adapters are implemented against documented APIs and offline contract fixtures only; there is no live paid-account transcript. | This is the one gap that no amount of repository polish can close. | Not hidden: README status table, this report, `IMPLEMENTATION_STATUS.md` and the release notes all label it. See §6 P0. |

---

## 2. What the standards require (dated sources)

| Source (accessed 2026-12-30) | Requirement | Relevance to CloudForge |
|---|---|---|
| GitHub Docs — [Best practices for repositories](https://docs.github.com/en/repositories/creating-and-managing-repositories/best-practices-for-repositories) | README, license, citation file, contribution guidelines, code of conduct; enable free security features (Dependabot alerts, secret scanning, code scanning, private vulnerability reporting) and use branch protection/rulesets. | Drove README/CoC/CITATION/community files; security features and rulesets need maintainer settings (§6). |
| GitHub Docs — [About community profiles](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/about-community-profiles-for-public-repositories) | Community profile checks for README, CODE_OF_CONDUCT, LICENSE, CONTRIBUTING, issue templates, PR template. | Health 85% → re-check after merge; CoC + issue config now in tree. |
| GitHub Docs — [Security hardening for GitHub Actions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions) | Least-privilege `GITHUB_TOKEN`; pin third-party actions to a **full-length commit SHA**; never store secrets in workflow files; prefer `pull_request` over `pull_request_target`. | CI uses `permissions: contents: read`; release uses `contents: write` only; all actions pinned by full SHA (verified with `git ls-remote` peeled tags). |
| Open Source Guides — [Starting an Open Source Project](https://opensource.guide/starting-a-project/) | Pre-launch checklist: LICENSE, README, CONTRIBUTING, CODE_OF_CONDUCT, clean issue queue, no secrets in history, someone committed to triage, ≥2 admins. | All documentation items done; issue queue is empty; triage/admin commitments are social, not code. |
| [OpenSSF SCM Best Practices — GitHub configuration](https://best.openssf.org/SCM-BestPractices/github) | Branch protection, required reviews/status checks, 2FA, least-privilege tokens, pinned action dependencies, SECURITY.md. | Branch protection on `main` exists (API reports `protected: true`) with `all-green`; reading exact protection settings needs a token scope the current integration lacks (§6). |
| [Post Your Build Ideas — Open Source Launch Checklist](https://postyourbuildideas.com/checklists/open-source-launch-checklist) (published 2026-11-13) | Repository first, release second, announcement third; a stranger must get a result in five minutes; About box + ≤20 topics + social preview; tag a release with notes; seed 3–5 starter issues; write boundaries down. | Drove the 5-minute Quickstart + mock demo, release gate, starter-issue recommendation, and SUPPORT boundaries. |
| [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/) · [Semantic Versioning 2.0.0](https://semver.org/) · [Contributor Covenant 2.1](https://www.contributor-covenant.org/version/2/1/code_of_conduct.html) | Human-readable changelog, SemVer, adopted CoC with enforcement contact. | `CHANGELOG.md` keeps historical sections and gains `[0.4.0]`; `CODE_OF_CONDUCT.md` is Contributor Covenant 2.1 with an enforcement contact. |

**Synthesis — the launch checklist CloudForge is held to**

1. A stranger understands the product, its honesty status, and its safety
   model from the first screen of the README.
2. Installation works with one command on a clean Linux, macOS, or Windows
   machine, without admin rights, and upgrades in place.
3. CI is green on every supported OS/Python combination, and a single required
   check (`all-green`) gates `main`.
4. A tagged release is reproducible: version == tag, artifacts validated,
   checksums published, no unpublished registry implied.
5. Community health files exist in the locations GitHub detects.
6. Known limitations are stated in the same places that state capabilities.

---

## 3. Competitive benchmark (GitHub API snapshot, 2026-12-30)

Method: `gh api repos/<owner>/<repo>` for each row; contributors from the
paginated `contributors` endpoint (`Link: rel="last"`). Numbers are rounded as
returned and will drift. "Discussions" = `has_discussions`.

### 3.1 Reference-class projects (what "world-class" looks like on GitHub)

| Project | Stars | Forks | Open issues* | License | Discussions | Contributors |
|---|---:|---:|---:|---|:--:|---:|
| [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | 141,238 | 28,121 | 3,562 | MIT | ✅ | 2,561 |
| [ollama/ollama](https://github.com/ollama/ollama) | 191,898 | 20,013 | 5,429 | MIT | ❌ | 650 |
| [vllm-project/vllm](https://github.com/vllm-project/vllm) | 99,856 | 27,020 | 14,775 | Apache-2.0 | ✅ | 4,604 |
| [sgl-project/sglang](https://github.com/sgl-project/sglang) | 40,318 | 12,158 | 9,904 | Apache-2.0 | ✅ | 2,661 |
| [open-webui/open-webui](https://github.com/open-webui/open-webui) | 162,492 | 23,528 | 317 | NOASSERTION | ✅ | 899 |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | 66,383 | 14,548 | 6,533 | NOASSERTION | ✅ | 2,034 |
| [Aider-AI/aider](https://github.com/Aider-AI/aider) | 50,650 | 5,228 | 2,105 | Apache-2.0 | ❌ | 182 |
| [continuedev/continue](https://github.com/continuedev/continue) | 36,755 | 5,664 | 906 | Apache-2.0 | ❌ | 507 |
| [lmstudio-ai/lms](https://github.com/lmstudio-ai/lms) | 5,538 | 491 | 357 | MIT | ❌ | 13 |

\* GitHub's `open_issues_count` includes open pull requests.

### 3.2 Direct / adjacent niche

| Project | Stars | Forks | Open issues | License | What it is |
|---|---:|---:|---:|---|---|
| [LLMPanel/llmpanel-oss](https://github.com/LLMPanel/llmpanel-oss) | 6 | 1 | 0 | AGPL-3.0 | "Deploy LLMs on any GPU, anywhere" — linked to llmpanel.io hosted product. |
| [ugudlado/hopper](https://github.com/ugudlado/hopper) | 1 | 1 | 1 | none | Personal Bash GPU-rental harness: vLLM pod on Vast.ai/RunPod, exposed over Tailscale, terminates when the daily budget is spent. |
| **mishraxram/Cloudforge-** | **0** | **0** | **4** (PRs) | **MIT** | This project: cross-platform Python CLI/wizard, budget guards, SSH tunnel or authenticated proxy, 7 coding-agent adapters, 5 engines, honest mock-first testing. |

### 3.3 What the numbers mean

- **Do not compete on model serving.** llama.cpp, vLLM, SGLang, Ollama and LM
  Studio are the engines CloudForge *orchestrates*. Competing feature-for-feature
  with them would be a category error; CloudForge's value is the path from a
  laptop to a rented GPU *without leaving the terminal* and *without leaking an
  unauthenticated inference port*.
- **The agent side is crowded but complementary.** Aider, Continue, OpenCode,
  Codex CLI and Claude Code are the clients CloudForge configures. CloudForge
  does not replace them; it supplies the remote model and secure plumbing they
  lack out of the box.
- **The direct niche is genuinely thin.** Two public near-analogues have 1 and 6
  stars, and the closest (hopper) is a single-user Bash script for a different
  security model (Tailscale vs. SSH tunnel/authenticated localhost proxy). That
  is both **white space** and **a warning**: demand for "rent a GPU from my
  laptop and wire it into my coding agent" is unproven. Launch messaging should
  target the specific pain (local VRAM limits + unsafe exposed Ollama ports +
  surprise GPU bills), not broad "AI platform" language.
- **What the leaders have that CloudForge can copy now:** a crisp one-line
  description, topic tags, a release with readable notes, a green CI badge, a
  visible community profile, and reproducible install instructions. What they
  have that CloudForge cannot fake: production usage evidence and contributor
  mass. `hopper`/`llmpanel-oss` show that a tiny repo still looks credible when
  the README states exactly what is implemented and what is not.

---

## 4. Gap analysis at `58118a0` → fixes shipped in 0.4.0

### 4.1 Install & first-run experience

| Before | After |
|---|---|
| `install.sh` Linux-only assumptions; `install.ps1` splatted arguments incorrectly and could trip PowerShell 7.4 native-command error handling; no shared logic; piped installs untested. | `scripts/bootstrap.py` owns venv creation, install/upgrade, extras fallback, PATH changes, help, and argument forwarding. `install.sh` / `install.ps1` handle local checkout *and* remote archive (`curl \| bash`, `irm \| iex`), with `CLOUDFORGE_REPO`, `CLOUDFORGE_REF`, `CLOUDFORGE_ARCHIVE_URL` overrides. `install.command` delegates. |
| No test coverage for installer logic. | `tests/test_installer.py` (offline): help text, run-from-source, `CLOUDFORGE_HOME`, argument forwarding, core fallback messaging, pip fallback on extras failure, launch binary selection, idempotent shell PATH block, never overwriting a foreign `~/.local/bin/cloudai`. Plus CI `installer-smoke` executes real local and remote-path installs on Ubuntu, Windows and macOS. |
| Extras failure could leave `cloudforge` looking installed when Typer/Rich were missing. | `_branded_available()` probes `import typer, rich`; core-only installs recommend and launch `cloudai`, not a broken branded entry point. |

### 4.2 CI / release engineering

| Before | After |
|---|---|
| 4 macOS legs (`macos-latest`) competing with 8 Linux/Windows legs, no timeouts → all 4 cancelled, `all-green` red. | 9 test legs: Ubuntu 3.10/3.11/3.12/3.13/3.14, Windows 3.10/3.13, `macos-15` 3.10/3.13; `fail-fast: false`; `timeout-minutes: 25`. |
| Actions pinned to mutable major tags (`@v4`, `@v5`, `@v2`). | Pinned to verified full commit SHAs: `actions/checkout` v7.0.1, `actions/setup-python` v7.1.0, `softprops/action-gh-release` v3.1.1. Dependabot keeps them current. |
| No lint/package/install verification. | New `quality` job (ruff, Python/Bash/PowerShell syntax, `python -m build`, `twine check`, clean-venv wheel + extra smoke, both CLIs, `doctor` exit 0) and `installer-smoke` job (local + piped/scriptblock installs on all three OSes). `all-green` requires `[test, quality, installer-smoke]`. |
| Release workflow trusted any tag; no checksums; no artifact validation. | Release verifies tag == `v{pyproject version}`, builds sdist+wheel, runs Twine, installs the wheel with `[cloudforge]` in a clean venv, runs both CLIs and `doctor`, writes `SHA256SUMS`, publishes GitHub Release assets. PyPI publishing deliberately unwired (no trusted-publishing credentials exist). |

### 4.3 Packaging & code quality

- `0.4.0` in `pyproject.toml` and `cloudai_launcher.__version__`; a test
  (`tests/test_packaging.py`) now locks version equality, empty core
  dependencies, both console scripts, SPDX MIT + shipped LICENSE.
- PEP 639 metadata: `license = "MIT"`, `license-files = ["LICENSE"]`,
  setuptools ≥ 77; project URLs; classifiers for Python 3.10–3.14; keywords.
- `ruff` configured (`E4,E7,E9,F,I`, target py310) and clean on `src`, `tests`,
  `scripts`. Auto-fixes (import order, unused imports) plus manual fixes:
  - replaced semicolon-joined statements in `cli.py` parser setup;
  - removed dead locals in `health.py`, `providers/runpod.py`, tests;
  - renamed Typer's `ssh status` callback `status` → `ssh_status` with explicit
    command name `"status"` (no F811 collision with the top-level `status`);
  - per-file `F811` ignore for pytest fixture re-injections (`sshd_env`);
  - version assertions now use `cloudai_launcher.__version__` instead of a
    hard-coded `0.3.0`.

### 4.4 Documentation & community

- `README.md`: rewritten. Verified-vs-pending status table, accurate install
  commands (`CLOUDFORGE_REF=v0.4.0` *before* `bash`), mock demo, real-cloud
  path, supported matrix, agent protocol gates, 313-test count, CI coverage,
  safety model, docs index, links to this report.
- `IMPLEMENTATION_STATUS.md`: added dated 0.4.0 launch-readiness evidence; kept
  prior dated sections for auditability.
- `CHANGELOG.md`: `[0.4.0]` section with Added/Changed/Fixed/Security/Notes.
- `docs/REQUIREMENT_TRACEABILITY.md`: criteria 1 (one-command install) and the
  deliverable/test rows updated to reflect verified installer + CI state.
- New: `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), `SUPPORT.md`,
  `CITATION.cff`, `.gitattributes`, `.github/ISSUE_TEMPLATE/config.yml`.
- `CONTRIBUTING.md`: `all-green` gate description updated to include quality
  and installer-smoke jobs.

---

## 5. Verification evidence (actually executed on 2026-12-30)

| Check | Result |
|---|---|
| `pytest tests -q` on Python 3.12.16 (Linux x86_64, OpenSSH available) | **313 passed**, 0 skipped, ~64 s |
| `pytest tests -q` on fresh Python 3.14.10 venv | **313 passed** |
| `ruff check src tests scripts` | `All checks passed!` |
| `python -m build` | `cloudai_launcher-0.4.0.tar.gz` + `cloudai_launcher-0.4.0-py3-none-any.whl` |
| `twine check dist/*` | PASSED for wheel and sdist |
| Wheel install with `[cloudforge]` in clean venv | `cloudforge --version` → `cloudforge 0.4.0`; `cloudai --version` → `cloudai 0.4.0`; `cloudai doctor` → exit 0 |
| Local `./install.sh --version` with `[cloudforge]` (temp HOME/data) | creates venv, installs extras, links both CLIs, prints `cloudforge 0.4.0` |
| Installed CLIs after installer | `cloudforge --version`, `cloudai --version` → 0.4.0; `cloudforge doctor` → exit 0 |
| Piped install (`bash < install.sh` with `CLOUDFORGE_ARCHIVE_URL=file://...`) | core fallback + `--version` forwarding verified locally on Linux; real smoke on Ubuntu/Windows/macOS configured in CI (first run after push) |
| CI (GitHub Actions) on this branch | **Pending push** — the authoring environment's GitHub integration token was read-only for this public repo, so the branch could not be pushed here; the workflow is validated locally with `actionlint` and `yaml.safe_load`, and the first real run happens when the branch is pushed |

Full chronological evidence, including pre-0.4.0 history, is in
[`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md).

---

## 6. What is still open (ranked)

### P0 — before a public "look what I built" announcement

1. **Supervised real-cloud session (one run).** Provision a cheap GPU on
   RunPod or Vast.ai (or an existing free VM), execute `remote-setup.sh`, run
   `test-endpoint`, open the tunnel, and start a real coding-agent session.
   Record the transcript (redacted) in `IMPLEMENTATION_STATUS.md` and change
   only the labels it proves. Everything in 0.4.0 is ready for this; it needs a
   paid/free account and a human watching the bill.
2. **Maintainer GitHub settings (the current integration token receives 403
   on all of these):**
   - replace the About description with e.g. *"Run open-weight coding models
     on cloud GPUs and connect local coding agents over a secure tunnel — one
     wizard from cloud account to configured agent."* (remove the
     `" Topics add karo: ..."` artefact);
   - add ≤20 topics: `llm`, `ai-agents`, `coding-agent`, `ollama`, `gpu-cloud`,
     `runpod`, `vast-ai`, `vllm`, `self-hosted-ai`, `cli`, `python`, `tui`;
   - set the homepage if a docs site exists (otherwise leave empty rather than
     pointing at a 404);
   - enable **Discussions**, disable the unused **Wiki**;
   - enable Dependabot alerts, secret scanning + push protection, private
     vulnerability reporting, and CodeQL/code scanning (all free for public
     repos);
   - upload `assets/social-preview.png` as the social preview image;
   - confirm branch protection on `main` (or add a ruleset) requires the
     `all-green` check and a PR, and restrict force-pushes/deletions.
3. **Re-check community profile** after merge: should detect CoC, issue
   config, PR template, CONTRIBUTING, README, LICENSE (target 100%).
4. **Close superseded Dependabot PRs #7/#8/#9** after merge (this branch
   already pins newer versions than they propose).

### P1 — next engineering wave (2–4 weeks)

- **Real-cloud E2E on a second provider** (Vast.ai) to catch API drift.
- **Protocol translator M3**: Codex CLI (Responses API) and Claude Code
  (Anthropic Messages) against Chat-only engines — the largest remaining
  product gap, already honestly gated.
- **Security hardening M2 remainder**: `pip-audit`, `mypy` on provider /
  transport modules, coverage floor, and pinning/checksumming upstream engine
  install scripts.
- **Demo assets**: a 30–60 s terminal recording (asciinema/GIF) of the mock
  wizard and a `doctor` run — the README has static PNGs; a moving demo
  converts far better on launch posts.
- **PyPI trusted publishing** once the maintainer decides to publish: add
  `pypa/gh-action-pypi-publish` with OIDC, no API token, after a dry-run
  workflow. Until then keep saying "not yet on PyPI".
- **Seed 3–5 starter issues** labelled `good first issue` (e.g. new agent
  adapter template, Windows docs screenshots, additional model catalog rows).

### P2 — later

- Idle auto-shutdown + cost alerts (spec §5), tunnel supervision
  (systemd/launchd user units), pinned engine installers.
- Windows/macOS execution pass for real remote flows (CI runs the suite and
  installers, not a cloud session).
- Separate `/docs` site only if content outgrows Markdown; avoid a second
  source of truth until then.

---

## 7. Launch playbook (order matters)

1. Merge the `release/v0.4.0` PR with `all-green`; apply the P0 GitHub settings.
2. Tag `v0.4.0`; confirm the Release workflow publishes wheel, sdist,
   `SHA256SUMS`, and rewrite the release body with the "Verified vs pending"
   table (do not let auto-generated PR titles be the only notes).
3. Run the supervised real-cloud session; publish a short "what worked / what
   broke" thread or blog post with the transcript. This is the proof asset no
   competitor in the niche has published.
4. Open 3–5 starter issues; pin a "Read this first: current verified status"
   issue or Discussions post.
5. Announce where the specific pain lives: r/LocalLLaMA, Hacker News "Show
   HN", OpenCode/Aider/Continue community channels, awesome-selfhosted lists.
   Lead with "your laptop, cloud GPU, safe tunnel, capped budget" — never
   "free GPU".
6. Respond to the first issues quickly; tag `good first issue` and `help
   wanted`; keep `main` green and cut a patch release for any installer bug.

---

## 8. Sources

Accessed 2026-12-30 unless dated otherwise:

- GitHub Docs — Best practices for repositories:
  <https://docs.github.com/en/repositories/creating-and-managing-repositories/best-practices-for-repositories>
- GitHub Docs — About community profiles:
  <https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/about-community-profiles-for-public-repositories>
- GitHub Docs — Security hardening for GitHub Actions:
  <https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions>
- GitHub Docs — Managing a branch protection rule:
  <https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/managing-a-branch-protection-rule>
- GitHub Actions runner images (OS labels such as `macos-15`):
  <https://github.com/actions/runner-images>
- Open Source Guides — Starting an Open Source Project:
  <https://opensource.guide/starting-a-project/>
- OpenSSF — SCM Best Practices (GitHub configuration):
  <https://best.openssf.org/SCM-BestPractices/github>
- Post Your Build Ideas — Open Source Launch Checklist (published 2026-11-13):
  <https://postyourbuildideas.com/checklists/open-source-launch-checklist>
- Keep a Changelog 1.1.0: <https://keepachangelog.com/en/1.1.0/>
- Semantic Versioning 2.0.0: <https://semver.org/>
- Contributor Covenant 2.1:
  <https://www.contributor-covenant.org/version/2/1/code_of_conduct.html>
- Live repository and competitor statistics: GitHub REST API via `gh api`,
  2026-12-30.
- Provider, model, engine and pricing research: [`RESEARCH.md`](../RESEARCH.md)
  (checked 2026-12-28) and [`docs/FREE_TIER.md`](FREE_TIER.md).
