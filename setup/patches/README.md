# Environment patch mappings

These files are the authoritative implementation of selectable system
components. The catalogue in `setup/n0ct_setup/catalog.py` contains UI
metadata and references to these patches; it must not duplicate package names
or package-source classifications.

- Catalogue add/remove references are relative to `/usr/share/N0ctOS/patches`.
- CMake installs this directory into that shared N0ctOS patch tree.
- Each selectable component has an `.add.yaml` and a `.remove.yaml` patch.
  Components that represent the same resource (VS Code, Zed, CMake, Ninja and
  native debuggers) reuse one patch pair and declare the same `shared_id`.
- The backend resolves the complete desired selection first, deduplicates
  repeated patch paths, and passes the ordered list to one explicit
  `n0ct-patch` batch. Explicit runs are not registered in patch history; the
  source of truth for selected environments is `system.json`.
- Package membership and package targets are read from the referenced
  `.add.yaml` file's `packages.add` section. Installed-state detection derives
  its package set from those files and compares it with pacman's local
  database. Patches with no package operations (for example, upstream
  installer downloads) remain valid non-package components.
- The patch's package operations are dispatched unchanged through
  `n0ct-patch`; package operations are delegated to N0ctOS / `n0ct-pkg`
  according to the patch implementation.
- Official Minecraft mod-loader installers and the vanilla server JAR are
  downloaded from their respective upstream metadata feeds at apply time.
  Installer files are stored under `/opt/n0ctos/minecraft`; removing a
  component deletes only the installer/server binary, not user worlds or
  server data.
- Patches use only the fields and execution phases documented in
  `PATCH FILES.md`. They have no automatic rollback. Test changes on a
  disposable system and preview them with `n0ct-setup plan` /
  `n0ct-setup apply --dry-run` before applying.

To add a catalogue component, create its add/remove YAML pair, reference the
pair from `patches.add` and `patches.remove`, and run the environment patch
unit tests. Shared resources should reuse the existing patch pair and declare
the same `shared_id` in the catalogue. If two components share one resource,
they must use the same add/remove patch pair and package operations.
