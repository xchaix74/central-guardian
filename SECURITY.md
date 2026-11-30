# Security Policy

## Supported

v2.0.0 only. Older v1.x is not supported.

## Contact - no email

No email is published for this project. Use GitHub only:

- General questions: open a GitHub Issue in this repo. The maintainer is `@xchaix74`.
- Vulnerability: DO NOT open a public Issue. Use GitHub private vulnerability reporting in the Security tab of this repo.

## Reporting a vulnerability

Report privately with:

- what you found
- steps to reproduce
- impact
- a fix suggestion if you have one

Do not include secrets, tokens, or private pool contents in the report.

## Rules

- CG never stores credentials in pool filenames, DB, or logs. Do not put tokens in URLs you pass to cg-fetch.
- Pool files are artifacts only. Do not put private keys, .env with secrets, or personal data into the pool.
- cg-fetch follows HTTP redirects (e.g. HuggingFace CDN). It does not execute downloaded files. Wheels are downloaded via pip download, not executed by CG.
- Errors go to `central.db` table `cg_errors`. Do not paste full logs with paths or tokens into public issues.
