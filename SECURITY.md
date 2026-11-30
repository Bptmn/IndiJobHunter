# Security policy

## Reporting a vulnerability

Please report a vulnerability privately, through GitHub: the **Security** tab of this repository, then **Report a vulnerability**. Do not open a public issue for it. Say what you found, how to reproduce it and what it lets someone do. This is a personal project, so the answer comes on a best-effort basis, within a week or so.

## In scope

- The code and configuration in this repository: the API, the interface, the database migrations, the two images and the compose file.
- The author's own instance, through its code only: no load test, no automated scan, no password guessing.
- A secret or a real person's data found in the repository or its history: it should hold none.

## Out of scope

- The sites the sources read, the services the project uses (OpenRouter, LangSmith, Resend and the rest), and the reverse proxy with HTTPS a deployment sits behind, whichever it is (Dokploy is one): report to them.
- How the sources read sites. They read public pages whatever the sites' terms, for a personal, non-commercial use: that is a choice of the project, set out in the README's disclaimer, not a vulnerability.

## What is protected, and how

[docs/security.md](docs/security.md) lists the measures in place and what is left as an idea: the browser never reaches the database, only the app's password signs in, a session is valid or not and carries no user identity, as the app has one user, and offer text is untrusted everywhere.
