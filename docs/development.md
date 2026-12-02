# Development and evidence

Use the isolated project Python for installation, CLI execution and tests. Keep the global DevBridge installation separate. DevBridge 0.4.1 supports `run -- COMMAND ...`, `report`, `collect`, `apply` and `rollback`. Its help banner still mentions an older version; `--version` and installed package metadata identify 0.4.1. `run --help` only prints invocation syntax. `report` inventories the project and summarizes recorded evidence; it does not run tests itself. Pytest is integrated by recording an external command rather than through a dedicated pytest plugin.

No DevBridge source is copied or modified. Evidence includes command exit status, duration and captured stdout/stderr in `.dev_bridge/evidence`. Raw report output is opt-in with `--include-output`. Reports are ignored because paths, environment details and future certificate data can be private.

The initial global Python had unrelated dependency conflicts (NumPy, Pillow and cachetools consumers). They were left untouched. Local installation and `pip check` validate only the isolated environment. Local diagnostics and final execution details belong in ignored `docs/local-validation/` and `DEV_REPORT.md`.

For sandbox ownership differences, scope Git trust to the individual command with `git -c safe.directory=<absolute-project-path> ...`; do not relax trust globally. Configure the existing origin only when missing. Never force push or publish without an explicit request.
