> **Base branch:** feature work targets **`development`**; only release PRs (`development → main`) target `main` (protected — requires green `all-green` CI). See `CONTRIBUTING.md`.

## What this changes

<!-- One or two sentences. Link related issues. -->

## Verification (required)

<!-- Paste the exact commands you ran and their outcomes. "It compiles" is not verification. -->

- [ ] `python3 -m pytest tests -q` — _paste result line_
- [ ] Mocked/demo flow exercised (if behaviour changed): _describe_
- [ ] No real cloud resources were created / no real keys used in tests

## Safety checklist

- [ ] No paid provisioning path added without `guard_paid` + budget-cap respect
- [ ] No new public network exposure (remote engines stay on `127.0.0.1`)
- [ ] No literal secrets written to configs/logs; agent configs backed up before merge
- [ ] Models still download only on the remote machine
- [ ] Pricing/quota claims cite a dated source (updated `RESEARCH.md` if changed)

## Docs

- [ ] `CHANGELOG.md` updated under *Unreleased*
- [ ] `IMPLEMENTATION_STATUS.md` updated with evidence (if status changed)
