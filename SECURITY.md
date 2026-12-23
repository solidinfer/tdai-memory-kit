# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| `0.1.x` | Yes       |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report privately via one of the following channels:
- **GitHub Private Vulnerability Reporting:** Use the **Security → Report a vulnerability** tab in this repository.
- **Email:** `hello@solidinfer.com`

Please include:
1. A clear description of the vulnerability and potential impact.
2. Steps to reproduce or a minimal proof of concept.
3. Any suggested remediation (optional).

We aim to acknowledge reports within **48 hours** and provide a status update or
patch plan within **7 days**.

## Security Notes for Users

- Never commit `.env` files, `TDAI_USER_KEY`, `TDAI_GATEWAY_API_KEY`, or `TDAI_KNOWLEDGE_API_KEY`.
- `tdai-mem init` writes secrets templates separately from `config.json` with `chmod 600`.
- `tdai-mem doctor` masks all secret values in both terminal and `--json` output.
