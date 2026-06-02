# Contributing

This repository uses a split structure:

- `workspace_manager/` is the active software under development
- repository-level guidance files live at the root
- legacy reference material is kept outside the initial software-only upload

## Workflow

1. Create a short-lived feature branch from the default branch.
2. Make changes in the active software tree first, especially under `workspace_manager/`.
3. Keep repository documentation concise and focused on how to work with the software snapshot.
4. Keep legacy reference material outside the initial upload unless you are explicitly restoring it.
5. Open a pull request when the change is ready for review.

## Branch Naming

Use a prefix that describes the work:

- `codex/` for Codex-driven work
- `feature/` for feature work
- `fix/` for bug fixes
- `docs/` for documentation-only changes

Examples:

- `codex/workspace-manager-refactor`
- `feature/add-project-bootstrap`
- `fix/delete-form-warning`

## Review Checklist

- The change is made in the active tree, not in the archive, unless the task is archival.
- `CHANGELOG.md` is updated for user-visible or workflow-impacting changes.
- Generated files and local scratch artifacts are not committed.
- The repository still reads cleanly from the root `README.md` and `workspace_manager/README.md`.

## Notes

- For `workspace_manager` changes, prefer editing the local source tree first and verify before any deployment copy.
- Keep physical WaferID workspace paths separate from product-line symlink index paths.
