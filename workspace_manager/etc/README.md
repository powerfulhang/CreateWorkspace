# workspace_manager Configuration Guide

This directory contains every configuration file that users are expected to
edit. Start here before changing any Python code.

## Recommended edit entry points

1. `settings.yaml`
   - Primary deployment entry point.
   - Edit software paths, admin accounts, SOS defaults, and project behavior
     overrides from one place.
   - Preferred file for server migration or environment setup changes.

2. `workspace.yaml`
   - Edit project behavior.
   - Examples:
     - `function_presets`
     - `workspace_defaults.fixed_workspace_members`
     - `ip_references`
     - fallback SOS server list

3. `personnel.yaml`
   - Edit selectable designer/personnel lists shown in Add Project.
   - Department/grouping here is for UI organization, not SOS behavior.

4. `pdk_map.yaml`
   - Register new foundries/processes.
   - Maps each `Foundry + Process` to templates and flow requirements.

## Low-level files

- `runtime.yaml`
  - Keep as the software's low-level baseline.
  - Edit only when changing launcher/runtime details such as `wm_env`,
    replay mode, or install-specific defaults.

- `env.sh`
  - Shell launcher override for `PYTHON3`.
  - Only edit when the default `python3` in PATH is not usable.

## Adding a new foundry/process

Use `process_template/` as the starting point:

- `process_template/pdk_map_entry.yaml`
- `process_template/sos_config/example_process_sosd.cfg`
- `process_template/eda_config/module_temp_example_process.cshrc`
- `process_template/pdk_config/ExampleFoundry/ExampleProcess/default/`

Validation command:

```bash
python bin/validate_process_config --foundry <Foundry> --process <Process>
```
