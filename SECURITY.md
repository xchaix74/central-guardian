# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 3.0.0   | ✅ Yes     |
| 2.1.0   | ❌ No      |
| 2.0.1   | ❌ No      |
| 2.0.0   | ❌ No      |
| 1.x     | ❌ No      |

Use `3.0.0` only for new installs. Older versions are not supported and will not receive security fixes.

## Contact - No Email

No email is published for this project. Use 【entity-GitHub¦canonical_name=GitHub】 only:

- General questions: open a 【entity-GitHub¦canonical_name=GitHub】 Issue in this repo. The maintainer is `@xchaix74`.
- Vulnerability: DO NOT open a public Issue. Use 【entity-GitHub¦canonical_name=GitHub】 private vulnerability reporting in the Security tab of this repo.

## Reporting a Vulnerability

Report privately with:

- what you found
- steps to reproduce
- impact
- a fix suggestion if you have one

Do not include secrets, tokens, or private pool contents in the report.

## Rules

- CG never stores credentials in pool filenames, DB, or logs. Do not put tokens in URLs you pass to `cg-fetch`.
- Pool files are artifacts only. Do not put private keys, `.env` with secrets, or personal data into the pool.
- `cg-fetch` follows HTTP redirects (e.g. HuggingFace CDN). It does not execute downloaded files. Wheels are downloaded via pip download, not executed by CG.
- Errors go to `central.db` table `cg_errors`. Do not paste full logs with paths or tokens into public issues.
- LAN only. Do NOT open port `8440` to public internet without firewall / token. Regular users access CG only via HTTP + api-key, no SSH to CG server.
