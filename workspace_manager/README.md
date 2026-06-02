# workspace_manager

This is the active Python implementation of the CreateWorkspace workflow.

## Start Here

1. Read [`etc/README.md`](./etc/README.md) for the editable configuration entry points.
2. Read [`../README.md`](../README.md) for the repository layout.
3. Read [`../CONTRIBUTING.md`](../CONTRIBUTING.md) before opening a branch or PR.
4. Read [`../docs/knowledge_base/README.md`](../docs/knowledge_base/README.md) for the active software knowledge base.

## Code Map

- `bin/` - command-line launchers and helpers
- `core/` - shared configuration, SOS, naming, and state logic
- `ui/` - Tkinter user interface code
- `workflows/` - init, add project, and delete workflows
- `skill/` - Jinja templates and helper code used by workflow execution
- `etc/` - editable runtime configuration and process templates
- `deploy/` - installation and deployment scripts

## Entry Commands

- `bin/wm`
- `bin/wm.csh`
- `bin/init_wafer`
- `bin/add_project`
- `bin/check_env`
- `bin/validate_process_config`

## Notes

- Prefer local edits in this tree before any deployment copy.
- Keep implementation changes aligned with the active knowledge base.
