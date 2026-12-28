# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities **privately** via GitHub's
"Report a vulnerability" button on the Security tab (preferred), rather
than opening a public issue. If that is unavailable, open a minimal issue
saying you have a security report and would like a private contact — do
not include exploit details, credentials, or proof-of-concept secrets.

We aim to acknowledge within a few days and will coordinate disclosure
timing with you.

## Scope notes

This tool handles cloud API keys and SSH access. By design it:

- resolves secrets env → OS keyring → `0600` file, and never logs them
  (`credentials.redact()` scrubs known secrets from output);
- refuses to provision paid resources without explicit confirmation and a
  budget-cap check;
- binds remote inference engines to `127.0.0.1` only (SSH tunnel /
  authenticated local proxy are the supported access paths);
- backs up coding-agent configs before merging and never embeds literal
  API keys in them.

Please never paste real API keys, SSH private keys, or account tokens into
issues, PRs, logs, or chat. Rotate anything you believe was exposed.

Full threat model: [`docs/SECURITY.md`](docs/SECURITY.md).
