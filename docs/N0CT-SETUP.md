# N0ctOS Setup Engine

N0ctOS Setup combines a standalone graphical installer/configurator with the
shared `n0ct-setup` configuration backend. The installer engine is a downstream
N0ctOS fork of Calamares 3.4.3, rebuilt as N0ct Setup rather than installed as
the upstream `calamares` application. There is no Quickshell setup frontend.
The package uses private N0ct Setup executable, library, module, QML, data,
configuration, CMake and Polkit namespaces, so it can coexist with the regular
Arch `calamares` package.

## Ownership

| Component | Responsibility |
|---|---|
| N0ct Setup UI | UI, install/modify mode, partitioning, bootloader and account-management pages |
| n0ct-setup | Catalog, templates, validation, detection/resolution/planning, state and patch selection |
| n0ct-patch | YAML patch interpretation and execution; supplied by N0ctOS and expected on `PATH` |
| NPK (n0ct-pkg) | Package add/remove/update operations requested by patches |

n0ct-setup does not implement another YAML engine or package manager.

## Configuration locations

- System state: /usr/share/N0ctOS/local/data/system.json
- Per-account preferences: ~/.config/N0ctOS/data/preferences.json

**Configuration files must never contain account identity details.** No
usernames, UIDs, GIDs, home-directory paths, account lists, passwords or account
metadata are written into either JSON scope. The OS account database is the
source of account information. N0ct Setup UI may carry a selected numeric UID
transiently in Global Storage/job arguments, but it must never persist that
identity.

System state records installed N0ctOS components and system settings:
environments, sessions, applications, kernels, driver selections, services and
related settings. Preferences record one account's defaults and user-level
choices. The preferences file is scoped by its location in that account's home
directory; it does not identify the account inside its contents.

System JSON is mode 0644. Per-account preferences are mode 0600. Writes are
atomic.

### Locale and timezone

The system configuration stores the effective locale map under
`settings.locale` and the IANA timezone identifier under
`settings.timezone`. The locale map includes `LANG`, `LC_CTYPE` and the
regional `LC_*` categories. `LC_CTYPE` is kept explicit so terminal
applications use a generated UTF-8 character classification locale.

On an installed N0ctOS system, the locale page initializes in this order:

1. Read `settings.locale` and `settings.timezone` from `system.json`.
2. If no valid saved pair exists, use the configured GeoIP strategy.
3. If GeoIP is unavailable or returns an invalid timezone, use the internal
   `Asia/Kolkata` default.

A saved pair takes priority over GeoIP. Manual timezone choices also take
priority over an in-flight lookup. The extra map-level GeoIP request is
disabled so it cannot overwrite the selected source of truth.

Modify-mode activation actively reconciles the real system with the selected
values: the backend enables the required UTF-8 entries in `/etc/locale.gen`,
runs `locale-gen`, writes `/etc/locale.conf`, and sets the system timezone.
This is deliberately a repair pass, not just a UI prefill. Leaving the page
persists changes made in the UI; unchanged settings are not regenerated again.
Fresh installs do not modify the live ISO: the Calamares `localecfg` job
generates locales in the target root and persists the resulting locale/timezone
pair to the target's `system.json`.

The backend entry points are `n0ct-setup locale apply` and
`n0ct-setup locale save`. Both use the same schema validation and atomic
system-state storage as the other system settings.

## Account authorization

Account context is resolved at runtime using the OS account database.

- An unprivileged process may target only its own account.
- A root-escalated process may target its original caller by default.
- Cross-account preference changes, system configuration changes and
  account creation require the original caller to belong to the wheel or sudo
  administrator group.
- The original caller is resolved from PKEXEC_UID or SUDO_UID when available.
  A direct root invocation is treated as administrator-level access.
- A target UID is transient input and is never persisted.
- `n0ct-setup accounts --json` exposes only the account rows the caller is authorized to select. This is transient UI data, not configuration state.
- Root is not a desktop-preferences target.
- --startup always uses the current logged-in account and rejects root.

This prevents a non-admin user from gaining cross-account preference access
merely because N0ct Setup UI or n0ct-setup was elevated for a privileged operation.
Administrators can still select other local accounts.

## Operating-system detection and UI style

N0ct Setup checks the N0ctOS product identity in
`/usr/share/N0ctOS/os-release` first, then falls back to
`/etc/os-release` and `/usr/lib/os-release`. This is intentional for an
Arch-derived N0ctOS system: the base distribution's `/etc/os-release` may
still identify the system as Arch while the product identity is maintained
separately.

The supported product IDs are:

- `n0ctos-iso`: use the fresh-install profile.
- `n0ctos`: administrators open Modify directly. The Welcome page provides
  **Install Again !!!** to explicitly launch the fresh-install profile.
  Unprivileged callers open the self-only Modify profile.

The startup log reports the detected ID, source file and selected settings
profile. If the profile is missing or unreadable, startup fails with the
exact profile path instead of silently loading the generic fallback.

The application forces Qt Fusion for both Qt Widgets and Qt Quick Controls.
The N0ctOS branding stylesheet is then applied over that base style. This
prevents the host desktop's Qt theme from changing the installer controls.

## Unprivileged self-only Modify mode

On an installed N0ctOS system, a caller who is not authorized to manage
other accounts is launched directly as the desktop user and receives the
separate `modify-user` N0ct Setup UI profile. This profile contains only the
`n0ctosusers` page and its execution job. It has no system configuration,
account creation, partitioning, filesystem, mount or bootloader operations.

Users in the `wheel` or `sudo` group are launched through `pkexec` and receive
the full Install/Modify selector. Before selecting the administrator profile,
N0ct Setup UI asks `n0ct-setup accounts --json` whether the original caller is
authorized to manage other accounts. The same backend authorization is
re-checked by every privileged operation; profile selection is not the
security boundary.

## Modify-mode account defaults page

Modify mode includes the `n0ctosusers` N0ct Setup UI view step. It consumes
`n0ct-setup accounts --json` to populate the account selector and
`n0ct-setup status --json --target-uid UID` to read the selected account's
preferences. The endpoint returns only the accounts the caller may select:
administrators can select ordinary local accounts, while non-admin callers
see only their own account.

The page currently edits common XDG application defaults. Installed desktop
entries are discovered from the selected account's local applications
directory and the system application directories. Changes remain in memory
while the page is open and are saved in the Modify execution phase by
`n0ct-setup apply`.

The selected UID exists only in N0ct Setup UI memory and as a process argument.
The temporary JSON template contains preference values only; it does not
contain account names, UIDs, GIDs or home paths. Adding and changing account
credentials is a separate part of the account-management implementation.

## Shared N0ctOS system settings

The Install and administrator Modify profiles use the same `n0ctossettings`
view module and execution job. The page is data-driven from
`n0ct-setup catalog --json`; it does not maintain separate Install and Modify
option lists. Install applies the template inside the mounted target system,
while Modify applies it to the currently booted N0ctOS system.

The shared page provides:
- Recommended and Advanced setup profiles.
- The fixed PipeWire, BlueZ and NetworkManager/iwd core stack as read-only
  platform information.
- CPU, PCI display/network/audio inventory, graphics recommendations and CPU
  microcode recommendations.
- Linux, linux-lts, linux-zen and linux-hardened kernel inventory, selection
  and headers toggles, while retaining detected custom kernels on Modify.
- Dynamic categories for environments, sessions, applications, power profiles,
  automatic updates, ZRAM, hardware, kernels, security, services and
  development. Only options actually supplied by the N0ctOS catalogue are
  selectable.

The Summary page is a read-only preview of the view steps' pending changes.
It does not call `jobs()` while collecting summaries, because jobs may hold
one-shot state such as a queued account password. Account/default-app changes
and the selected system configuration are reported before the execution phase.

**Environment catalogue:** Gaming and Development are populated with
composable profiles. Gaming includes Core and Minecraft; Development includes
Core, Rust, Go, JavaScript/TypeScript, Python, C/C++, Java and .NET.
Professional is exposed as a category tab but has no starter profiles yet.
Roblox is deliberately excluded. All applications, runtimes, launchers and
tools are optional; recommendation labels do not silently select or install
anything.

Each profile groups component options by purpose. Shared resources include
VS Code, Zed, CMake, Ninja and the native GDB/LLDB debugger set. Their
profile-specific catalogue entries use a common resource identity and one
add/remove patch pair. The resolver keeps each shared resource installed until
its last selected profile owner is removed. The UI displays all owning
profiles and disables a checkbox when the component is required elsewhere.
Wine and Wine Staging are declared as incompatible selections and surfaced as
a warning in the card before Apply.

The Environments page uses All, Gaming, Development and Professional tabs.
Only one profile card can be expanded at a time; cards start collapsed. Pending
changes are indicated on both their collapsed cards and the corresponding
category tab. Component selections and profile settings are staged until the
single Apply button is used. Modify mode applies immediately. During a fresh
install, Apply snapshots the desired environment state and queues the
target-aware job for Calamares' execution phase, after the target filesystem
has been prepared.

The system manifest records desired selections, not package version locks.
It records profile setting values under `settings.environments`. Package
versions continue to be resolved by the configured Arch repositories and AUR
helper at apply time; this is configuration reproducibility, not a byte-for-byte
or version-pinned Nix closure.

Environment patch files live in `setup/patches/environments` and are installed
to `/usr/share/N0ctOS/patches/environments`. The 86 catalogue components use
69 unique add/remove patch pairs after shared resources are deduplicated.
Package changes are expressed only through the documented `packages`
field and are delegated to `n0ct-pkg`; official Minecraft loader/server
installers are fetched from their upstream metadata feeds by explicit
`commands` blocks. The patch runner's YAML schema and supported operations
remain owned by N0ctOS. These environment patches set `meta.register: false`
and are sent through the runner's explicit-file batch, so `system.json` is the
source of truth for selected profiles rather than the automatic patch-history
records.

The patch runner has no rollback. A failure stops the batch, but changes
completed earlier in that batch may remain. The UI reports the apply failure
and does not update its in-memory baseline or claim that the desired state was
successfully saved. Users should review the N0ct-patch plan before applying
major changes.

The other catalogue domains remain unavailable until their reviewed options
and patch mappings are supplied. Kernel detection and selection are currently
read-only planning data; installing/removing kernel packages also needs
N0ctOS-owned patch mappings.

Keybindings are user-scoped in the backend schema, but there is not yet an
action registry or a session adapter that applies those bindings. They are not
presented as an editable working feature until that integration exists.

## Ownership boundary and installation hand-off

N0ctOS owns its base-system installation and the `n0ct-patch` implementation.
This repository owns the N0ct Setup UI frontend and the `n0ct-setup` configuration
backend. It does not implement a second Arch bootstrapper, clone the N0ctOS
repository, package `n0ct-patch`, or install/deploy that executable.

When a fresh-install configuration is applied, `n0ct-setup` resolves the
selected patch files and invokes the external `n0ct-patch` executable by name.
The executable must already be available on `PATH` in the environment where
the apply job runs. If it is missing, the apply operation fails clearly; this
repository does not silently download or replace it.

The N0ctOS installation flow is responsible for preparing the target system
and making its own base installer and patch tooling available. N0ct Setup UI
collects the install/configuration choices and runs the relevant `n0ct-setup`
jobs at the appropriate point in that flow. Modify mode works against the
already booted N0ctOS system and must not run partitioning, filesystem,
mounting or bootloader-installation steps.

## Fresh-install disk protection

When N0ct Setup UI is launched from an installed N0ctOS system (ID=n0ctos) and
the user chooses **Install N0ctOS**, the partition backend protects the disks
that currently contain /, /boot, /boot/efi and /efi.

The guard resolves mounted sources with findmnt, follows encrypted/LVM and
other block-device dependencies with lsblk, and protects the complete
parent-device chain. It blocks partition changes on those devices, selected
bootloader destinations on those devices, and reuse of those devices for the
new installation's root or EFI mountpoints. This is intentionally
conservative: it protects the parent disk, not only the individual mounted
partition.

The normal partition-page requirement blocks the user before execution. A
second guard job is placed at the beginning of the partition job list as a
backstop; if the plan is unsafe, no partition jobs are queued. If the running
root/EFI device chain cannot be identified, disk changes are blocked rather
than guessed.

This guard does not run for the live ISO profile (ID=n0ctos-iso) or Modify
mode (oem-setup: true). Modify mode has no partitioning, mounting,
filesystem-formatting or bootloader-installation stages.

## Session startup

Run n0ct-setup --startup from the per-user desktop-session startup helper.

The startup operation:

1. Resolves the calling account from the OS and refuses to run as root.
2. Reads the N0ctOS system configuration and the calling account's preferences.
3. Starts with system-wide `settings.xdg_defaults` as the baseline.
4. Applies per-account XDG defaults as overrides; a stored `null` preference
   explicitly clears a system-wide default.
5. Applies the resulting MIME defaults through `xdg-mime`.

It does not enumerate or store user identities, write another account's home,
or restart system services on every login. System services and privileged
settings are configured during deployment by patches, not at session startup.
The startup command is the session-time reconciliation entry point; additional
typed user-session adapters (such as keybinding backends) can be added without
moving package or privileged service management into the login path.

Example preferences content (no account identity fields):

    {
      "schema_version": 1,
      "xdg_defaults": {
        "x-scheme-handler/http": "firefox.desktop",
        "x-scheme-handler/https": "firefox.desktop",
        "text/html": "firefox.desktop"
      },
      "keybindings": {}
    }

## Commands

    n0ct-setup catalog --json
    n0ct-setup schema template --json
    n0ct-setup validate install.json --json
    n0ct-setup plan install.json --json
    sudo n0ct-setup apply install.json
    sudo n0ct-setup apply preferences-template.json --target-uid 1001
    n0ct-setup accounts --json
    n0ct-setup status --json
    n0ct-setup detect hardware --json
    n0ct-setup detect kernels --json
    n0ct-setup schema kernels --json
    n0ct-setup kernel-plan --mode fresh --json
    n0ct-setup kernel-plan --mode modify --add linux-lts --json
    n0ct-setup --startup
    n0ct-setup locale apply --json
    n0ct-setup locale apply --timezone Asia/Kolkata --values-json '{"LANG":"en_IN.UTF-8"}' --json

The --target-uid argument is transient. It is not written to templates,
system state or preferences. apply --dry-run asks n0ct-patch to render its
own dry-run summary and diffs, and does not persist configuration state.

## Arch package build

From an Arch Linux development environment:

    scripts/build-package.sh

The script builds an installable Arch package from the current working tree
and places the resulting `.pkg.tar.zst` file in `dist/`. Without arguments
it asks once whether to install the built package. Use:

    scripts/build-package.sh -i

to install automatically after a successful build, without an install
confirmation prompt. The script itself must run as an ordinary user;
`makepkg` must not run as root. Installation is performed through
`sudo pacman -U`.

Every build removes the previous `dist/` directory before packaging so an
old package can never be mistaken for the latest build. `dist/` is tracked
by Git. The Arch package workflow performs the same clean build, validates
and installs the result in its Arch container, then commits the single fresh
`.pkg.tar.zst` package to the same repository branch. This lets a checkout
of that branch retrieve the exact package produced by CI. Fork pull requests
are still built and tested, but CI never pushes artifacts into a contributor's
fork. The package must remain below GitHub's normal 100 MiB per-file limit.

The package contains the bundled N0ct Setup UI, N0ctOS-specific modules and
profiles, the `n0ct-setup` Python CLI/backend, and its schemas. It does not
provide, replace, or conflict with the upstream `calamares` package. The
desktop launcher starts the bundled UI for ordinary users on an installed
N0ctOS system and uses `pkexec` plus the private N0ct Setup Polkit action for
system installers and administrators. Under XWayland, the launcher grants
root local-display access only for the duration of the elevated UI and revokes
it when the process exits. The root process retains the original desktop caller as
`PKEXEC_UID`. N0ct Setup UI selects one of three settings profiles before module
startup: fresh install, administrator Modify, or self-only unprivileged Modify.
CMake's `INSTALL_CONFIG` option is enabled so module-specific `.conf` files and
the normal N0ct Setup UI settings fallback are installed alongside the N0ctOS profiles. The Python
backend is installed under `/usr/lib/n0ct-setup/python`, with schemas under
`/usr/share/n0ct-setup/schemas`. The N0ctOS tree remains separate under
`/usr/share/N0ctOS`. The package does **not** include `n0ct-patch`; the N0ctOS
installation must provide it on `PATH`.

## Catalog

The single Python CONFIG object in setup/n0ct_setup/catalog.py is the source
of truth exported to N0ct Setup UI. It currently defines metadata for environments,
sessions, applications, power profiles, automatic updates, ZRAM, hardware,
kernels, security, services, development and keybindings.

The fixed baseline is PipeWire/WirePlumber, BlueZ, NetworkManager and iwd as
the Wi-Fi fallback. Hardware and kernels are advanced sections; hardware
defaults to automatic detection and Linux Zen is the preselected kernel, not
the only supported kernel. Skin configuration, accessibility and dotfiles
are excluded.

The CLI must explain that custom keybinding editing is unavailable there and
requires the N0ct Setup UI graphical frontend. CLI users may still apply a
validated template created by N0ct Setup UI.

Hardware detection is read-only. It reports CPU vendor/microcode guidance, PCI display/network/audio devices, bound driver modules, virtualization and graphics recommendation profiles. It does not load a kernel module, install a package or write machine state. NVIDIA devices are explicitly flagged for generation/kernel-aware manual review.

Kernel inventory is available through `n0ct-setup detect kernels --json`. It reports the running kernel release, module directories, installed supported kernel packages, header packages, and the package that owns the currently running kernel when pacman can identify it. Detection is read-only and degrades to a partial inventory if the package database is unavailable.

The kernel selection policy defaults a fresh install to `linux-zen`, preserves all installed kernels in Modify mode, and removes a kernel only when removal is explicitly requested. A selection plan that would leave no kernel is rejected. Removing the currently running kernel is surfaced as a warning because its code remains loaded until reboot, while files needed for future module loading may be removed. `kernel-plan` returns the selected, added, removed, and preserved kernel IDs. Modify mode inspects the current package database by default; `--installed ID` can be repeated to provide an explicit target inventory. The planner does not install packages itself; actual kernel changes must be backed by N0ctOS-owned patch mappings and executed through `n0ct-patch`.

## Domain expressions and patch resolution

Each system option may declare only data references:

- `requires`: option references in `domain.option` form. Missing dependencies are added automatically, before the option that needs them.
- `conflicts`: incompatible option references, checked against the final installed-plus-requested selection.
- `patches.add` and `patches.remove`: ordered paths relative to `/usr/share/N0ctOS/patches`.

Example catalog entry:

```python
"hyprland": {
    "requires": ["environments.wayland"],
    "conflicts": ["sessions.gnome"],
    "patches": {
        "add": ["sessions/hyprland.yaml"],
        "remove": ["sessions/hyprland-remove.yaml"],
    },
}
```

These are references, not commands. Package names, install/remove operations,
file changes and service actions remain inside the referenced YAML patch files.
Catalog entries must not duplicate those operations.

The resolver is deterministic and idempotent. Already-installed dependencies
are not re-applied. A single-selection domain requires an explicit removal
when replacing its current option. A dependency cannot be removed while an
installed or newly selected option still requires it. Removal patches run
dependents-first; addition patches run dependencies-first. All selected patch
files are handed to one explicit `n0ct-patch` batch, which owns execution.

The `shared_id` field identifies one resource that may be selected by
multiple options (for example, one editor exposed in the Core and Rust cards).
The resolver records each selected profile option, but suppresses duplicate
installation and preserves the shared resource until all owners are removed.
This ownership is derived from the catalogue and selected system state; it is
not a second mutable owner database.

## Patch dispatch

Catalog options will reference patch files. n0ct-setup resolves those
references and invokes one ordered explicit batch, for example:

    n0ct-patch -p /usr/share/N0ctOS/patches \
      /usr/share/N0ctOS/patches/00-base.yaml \
      /usr/share/N0ctOS/patches/10-desktop.yaml --auto --color never

The explicit batch preserves supplied order and uses n0ct-patch's common
pipeline. n0ct-patch owns pre/package/file/command/post execution; merged
package operations go through NPK. Explicit patch runs are not added to
automatic applied-patch records. system.json is n0ct-setup's record of
selected system configuration.

## N0ctOS settings UI rollout

The settings experience is organized as independent Calamares pages with one
shared header/content shell. The shell uses the current N0ctOS palette:
primary `#F25CFF`, secondary `#8C42FF`, accent `#00E5FF`, surface
`#131626`, text `#E6EAF8`, highlight `#2A85FF`, highlight text
`#080A15`, and background `#0B0D17`. Existing widget-specific QSS rules
remain in place; the shared additions are scoped to common controls rather
than forcing every widget and scroll area transparent.

The page order is Accounts, Apps, Drivers, Updates, Environments, Power,
Sessions, Swap, and Advanced. The sidebar allows direct navigation among all
pages in the current show phase, while execution-phase boundaries and the
final incomplete-page validation remain enforced.

**Current implementation status**

- **Accounts:** uses the N0ctOS account backend in Install and administrator
  Modify mode. Install creates the primary account inside the target system.
  Modify supports account creation, full-name and login-shell changes,
  password updates, administrator membership changes, and guarded account
  removal. Standard-user Modify remains self-only; it does not expose system
  account management.
- **Apps:** functional XDG default-application selectors, a configurable
  `Package manager` handler, and an Open manager action. The default manager
  command is `shelly`; a selected installed desktop entry takes precedence.
  The Apply button writes defaults immediately in Modify mode and stages
  them for the newly created account during Install. The Open manager action
  launches the configured package manager as the original desktop user,
  restoring that user's home, X11 display authorization and session bus
  instead of launching a GTK application as the elevated Calamares process.
- **Drivers:** displays CPU, PCI device, current driver bindings, microcode
  hints, and vendor-based graphics recommendations. The automatic/manual
  driver policy can be saved. Driver installation, removal and update
  operations remain unavailable until reviewed N0ctOS package and
  `n0ct-patch` mappings exist.
- **Updates:** provides a single-choice policy page backed by the
  `automatic_updates` catalogue domain. It does not create a timer or enable
  a background updater when no reviewed policy and patch mapping is published.
- **Environments:** provides Gaming and Development category tabs,
  one-at-a-time collapsible profile cards, individual optional component
  selection, shared-component ownership labels, profile settings, pending
  warning indicators and a single global Apply action. The resolver deduplicates
  shared editor patches and retains shared tools until their final profile
  owner is removed. The starter catalogue includes Gaming Core/Minecraft and
  Development Core plus Rust, Go, JavaScript/TypeScript, Python, C/C++, Java
  and .NET. Professional is ready as a category but its profiles are future
  work. Minecraft downloads use official upstream metadata; no Roblox tools
  are included. All mutations are handed to explicit `n0ct-patch` add/remove
  patch batches.
- **Dropdowns:** account names, login shells, installed applications and
  catalogue options are sorted A–Z by their displayed labels.
- **Power, Sessions, Swap:** retain separate pages with the shared shell;
  their operational controls remain future work.
- **Advanced:** retains the existing kernel and catalogue-backed controls.
  Catalogue entries without reviewed options or `n0ct-patch` mappings remain
  unavailable rather than showing inert controls.

Fresh Install no longer schedules Calamares' stock Users module. The custom
N0ctOS Accounts page collects the primary account before Apps, then the
account-creation job runs against the target system during execution. It
recreates the standard optional supplementary groups when present, sets the
new home directory to mode `0700`, writes the target hostname as
`n0ctos-<username>`, and configures the `wheel` sudo rule for administrator
accounts. Apps defaults are applied only after that account exists.

The custom account flow intentionally leaves the root password unchanged;
it does not reuse or copy the new user's password to root. This differs from
the stock Calamares users-module default and avoids silently broadening access
to the root account. Environment-specific tool lists must remain filtered to
environments actually installed/enabled as the Environments catalogue is
populated.

## Development order

1. Architecture and data contracts.
2. Helpers: paths, account-context authorization, strict JSON validation,
   atomic state storage, XDG startup and explicit patch dispatch.
3. N0ct Setup UI install/modify modes and clickable navigation.
4. Domain expressions, dependencies, conflicts and patch mappings.
5. N0ct Setup UI configuration pages and multi-account management.
6. Hardware/driver detection and kernel resolution.
7. ISO integration and end-to-end tests.
