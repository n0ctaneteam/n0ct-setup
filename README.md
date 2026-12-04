# N0ctOS Setup

N0ctOS Setup is the standalone graphical installer and system configurator for
N0ctOS, paired with the `n0ct-setup` configuration backend.

This repository contains a downstream, N0ctOS-customized installer engine
based on the Calamares 3.4.3 codebase. It is built and installed as **N0ct
Setup**, not as the upstream `calamares` application. Its executable, shared
libraries, plugins, QML modules, configuration, desktop entry, Polkit action,
and data directories use N0ct Setup-specific names and paths. The Arch package
does not conflict with, replace, or provide the system `calamares` package;
both can be installed together.

## Components

| Component | Responsibility |
| --- | --- |
| `n0ct-setup-ui` | Graphical installer and configurator |
| `n0ct-setup` | Configuration catalog, validation, hardware detection, dependency resolution, state and patch dispatch |
| `n0ct-patch` | YAML patch execution, supplied by N0ctOS and expected on `PATH` |
| `n0ct-pkg` | Package operations delegated to by N0ctOS patches |

N0ctOS owns its base-system installation and `n0ct-patch`. This repository
does not bootstrap Arch, clone the N0ctOS repository, or implement another
YAML interpreter or package manager.

## Build

On Arch Linux, install the build dependencies and run:

```bash
scripts/build-package.sh
```

The script builds an installable `.pkg.tar.zst` package as the current user.
It asks before installing the package. Use `-i` to install automatically:

```bash
scripts/build-package.sh -i
```

Do not run the build script or `makepkg` as root.

## Runtime

Launch `n0ct-setup-ui` as the desktop user. Do not use `sudo`; the launcher
uses Polkit for privileged install and administration flows. For elevated
sessions under XWayland it grants root display access only for the duration
of the launch and revokes it when the UI exits.

The bundled UI executable lives under `/usr/lib/n0ct-setup/`; it does not
install `/usr/bin/calamares`. Application data and plugins live under
`/usr/share/n0ct-setup` and `/usr/lib/n0ct-setup`, with profiles under
`/etc/n0ct-setup`. The Python backend and its schemas use the same private
directory namespace.

See [docs/N0CT-SETUP.md](docs/N0CT-SETUP.md) for the architecture, state
contracts, account authorization, installation profiles, package build and
patch-dispatch behavior.

## Licensing

The embedded installer engine includes upstream Calamares code and retains
its applicable upstream file headers and licenses. N0ctOS-specific files
retain their own license notices. See [LICENSES](LICENSES) for the bundled
license texts.
