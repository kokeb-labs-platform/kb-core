# ADR-0043: GitHub-only contact

Status: Accepted (owner decision, 2026-12-13). Supersedes the public address of
[ADR-0008](ADR-0008-repository-naming.md) rule 6.

## Context

[ADR-0008](ADR-0008-repository-naming.md) rule 6 gave every repository of the kb family one public email address. An
email inbox is one more account to secure and watch, sits outside the review trail of the repositories, and puts an
address in every file and page that names it. GitHub already offers a private channel for vulnerability reports and
an organisation-wide place for questions.

## Decision

As of 2026-12-13 the project has no email address.

1. Security reports go through GitHub private vulnerability reporting on each repository (**Security** >
   **Report a vulnerability**), never through a public issue or pull request.
2. Other contact goes through GitHub Discussions at <https://github.com/kokeb-labs/.github/discussions>; bugs go
   to issues where a repository says so.
3. Commits use GitHub no-reply addresses.
4. Address checks allow only GitHub no-reply addresses (`noreply@github.com`, `*@users.noreply.github.com`) and
   placeholders (`example.com`).

## Consequences

- Reports and questions stay on GitHub, next to the code they concern, under the repository's own access rules.
- A reporter needs a GitHub account.
- Files and pages carry no email address, so the address checks flag any that appears.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Keep one role address | One more account to secure and watch, outside the repositories' trail |
| A mailing list or contact form | A service of its own to run, for no channel GitHub lacks |
