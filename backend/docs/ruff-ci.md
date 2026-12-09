# Ruff formatting on pull requests

The Ruff autoformat workflow handles Python files changed by a pull
request into `staging` or `master`. It uses the Ruff version in `backend/uv.lock`
and the options in `backend/pyproject.toml`. Keep the version pin in
`.github/workflows/ruff-autoformat.yml` in sync when the lock file changes.

For a same-repository feature branch opened by an owner, member or collaborator,
CI makes a formatting-only commit if needed. It never pushes to `staging` or
`master`, and the existing read-only lint, format and test checks still apply.
A second formatter run on that commit should do nothing. GitHub can require
**Approve workflows to run** for checks on an Actions-authored commit.

Forks, bots, shared release branches and branches that disallow bot pushes
must be formatted before merge. Run from `backend/`:

```sh
uv run --locked ruff format path/to/changed_file.py
```

When CI has generated a patch but cannot push it, download the
`ruff-autoformat` artifact and apply it from the repository root with
`git apply ruff-autoformat.patch`, then review and commit the result.
