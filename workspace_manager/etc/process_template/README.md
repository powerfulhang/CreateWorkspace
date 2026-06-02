# Process Template

Use this directory when registering a new foundry/process in
`etc/pdk_map.yaml`. These files are examples and should be copied/renamed,
not used in place.

Copy these files when adding a new foundry/process manually.

Target layout:

```text
etc/
|-- pdk_map.yaml
|-- sos_config/<process>_sosd.cfg
|-- eda_config/module_temp_<process>.cshrc
`-- pdk_config/<Foundry>/<Process>/default/
```

Recommended order:

1. Copy `pdk_map_entry.yaml` into `etc/pdk_map.yaml` and replace placeholders.
2. Copy `sos_config/example_process_sosd.cfg` to the real sosd template name.
3. Copy `eda_config/module_temp_example_process.cshrc` to the real module name.
4. Copy `pdk_config/ExampleFoundry/ExampleProcess/default/` to the real
   foundry/process directory and edit the contents.
5. Run the validation command below.

Validation:

```bash
python bin/validate_process_config --foundry <Foundry> --process <Process>
```
