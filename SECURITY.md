# Security Policy

## Supported Versions

Security fixes are provided for the latest released `0.x` version of Terraproof.

| Version | Supported |
| --- | --- |
| Latest `0.17.x` | Yes |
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

Terraproof's core inspection, checks, static linting (`lint`), and MCP server are designed to be **read-only and offline**:

- Local paths only (URLs, symlinks, VRT external sources, and embedded NUL bytes are rejected).
- Static linting parses Python/notebook ASTs without executing user code.
- Evidence bundles are **unsigned** local content bindings (`sha256`) and do not provide cryptographic authenticity or non-repudiation.
