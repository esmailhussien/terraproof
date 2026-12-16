# Security Policy

## Supported Versions

Security fixes are provided for the latest released `0.x` version of Terraproof.

| Version | Supported |
| --- | --- |
| Latest `0.18.x` | Yes |
| Older releases | No |

## Reporting a Vulnerability

**Do not report security vulnerabilities in public GitHub issues or pull requests.**

Please report vulnerabilities privately through GitHub Security Advisories:

- https://github.com/esmailhussien/terraproof/security/advisories/new

Include:

- A minimal reproduction (sample file, command, or input) without private credentials or confidential data.
- The Terraproof version (`terraproof --version`), Python version, and operating system.
- Expected versus observed security behavior (for example path traversal, symlink bypass, unintended network access, or code execution during static inspection/linting).

We aim to acknowledge reports within 7 days and coordinate a fix before public disclosure.

## Security Scope

Terraproof's core inspection, built-in checks, static linting (`lint`), verification hooks, and MCP server are designed to be **read-only, offline, and free of user-code execution by default**:

- Local paths only (URLs, symlinks, VRT external sources, and embedded NUL bytes are rejected).
- Static linting parses Python/notebook ASTs without executing user code.
- **Custom check plugins execute Python code and are opt-in only:**
  - Installed `terraproof.checks` entry points and `TERRAPROOF_PLUGINS` do **not** auto-load unless the operator explicitly sets `TERRAPROOF_ENABLE_PLUGINS=1` (`TERRAPROOF_DISABLE_PLUGINS=1` always overrides and disables auto-discovery).
  - `plugins = [...]` declared inside `terraproof.toml` / `terraproof.json` are **refused by default** unless the operator passes `--trust-project-plugins` (or `TERRAPROOF_TRUST_PROJECT_PLUGINS=1`). Project-declared plugins are **never** executed during `verify --plan`, MCP `verify_project`, or `.terraproof/verify_hook.py` Stop hooks.
  - Any report or evidence bundle that includes a custom check records `custom_checks_used: true`, the plugin's `source`, `version`, and `sha256` in `plugins`, and qualifies the human-readable grade as `Decision-grade (with custom checks)` (`جاهز للقرار (بفحوصات مخصصة)`).
- Evidence bundles are **unsigned** local/portable content bindings (`sha256`) and do not provide cryptographic authenticity or non-repudiation.
