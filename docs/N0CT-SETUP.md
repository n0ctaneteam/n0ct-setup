# N0ctOS Setup Engine

N0ctOS Setup is the shared configuration and deployment backend. Calamares is
the only graphical installer and configurator; there is no Quickshell setup
frontend.

## Ownership

| Component | Responsibility |
|---|---|
| Calamares | UI, install/modify mode, partitioning, bootloader and account-management pages |
| n0ct-setup | Catalog, templates, validation, detection/resolution/planning, state and patch selection |
| n0ct-patch | YAML patch interpretation and execution |
| NPK (n0ct-pkg) | Package add/remove/update operations requested by patches |

n0ct-setup does not implement another YAML engine or package manager.

## Configuration locations

- System state: /usr/share/N0ctOS/local/data/system.json
- Per-account preferences: ~/.config/N0ctOS/data/preferences.json

**Configuration files must never contain account identity details.** No
usernames, UIDs, GIDs, home-directory paths, account lists, passwords or account
metadata are written into either JSON scope. The OS account database is the
source of account information. Calamares may carry a selected numeric UID
transiently in Global Storage/job arguments, but it must never persist that
identity.

System state records installed N0ctOS components and system settings:
environments, sessions, applications, kernels, driver selections, services and
related settings. Preferences record one account's defaults and user-level
choices. The preferences file is scoped by its location in that account's home
directory; it does not identify the account inside its contents.

System JSON is mode 0644. Per-account preferences are mode 0600. Writes are
atomic.

## Account authorization

Account context is resolved at runtime using the OS account database.

- An unprivileged process may target only its own account.
- A privileged Calamares job may pass a numeric --target-uid for the account
  selected in the UI.
- A UID is transient input and is never persisted.
- Root is not a desktop-preferences target.
- --startup always uses the current logged-in account and rejects root.

This lets administrators configure other accounts while ordinary users can
configure only themselves.

## Fresh-install disk protection

When Calamares is launched from an installed N0ctOS system (ID=n0ctos) and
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

1. Resolves the calling account from the OS.
2. Refuses to run as root.
3. Reads and validates system.json.
4. Reads the calling account's preferences.json.
5. Applies configured XDG MIME defaults through xdg-mime.

It does not enumerate or store user identities, write another account's home,
or restart system services on every login. System services and privileged
settings are configured during deployment by patches.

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
    n0ct-setup status --json
    n0ct-setup --startup

The --target-uid argument is transient. It is not written to templates,
system state or preferences. apply --dry-run asks n0ct-patch to render its
own dry-run summary and diffs, and does not persist configuration state.

## Catalog

The single Python CONFIG object in setup/n0ct_setup/catalog.py is the source
of truth exported to Calamares. It currently defines metadata for environments,
sessions, applications, power profiles, automatic updates, ZRAM, hardware,
kernels, security, services, development and keybindings.

The fixed baseline is PipeWire/WirePlumber, BlueZ, NetworkManager and iwd as
the Wi-Fi fallback. Hardware and kernels are advanced sections; hardware
defaults to automatic detection and Linux Zen is the preselected kernel, not
the only supported kernel. Skin configuration, accessibility and dotfiles
are excluded.

The CLI must explain that custom keybinding editing is unavailable there and
requires the Calamares graphical frontend. CLI users may still apply a
validated template created by Calamares.

Hardware detection is read-only. It reports CPU vendor/microcode guidance, PCI display/network/audio devices, bound driver modules, virtualization and graphics recommendation profiles. It does not load a kernel module, install a package or write machine state. NVIDIA devices are explicitly flagged for generation/kernel-aware manual review.\n\nDomain option expressions and patch mappings are intentionally the next phase;
this commit establishes the contracts and helpers.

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

## Development order

1. Architecture and data contracts.
2. Helpers: paths, account-context authorization, strict JSON validation,
   atomic state storage, XDG startup and explicit patch dispatch.
3. Calamares install/modify modes and clickable navigation.
4. Domain expressions, dependencies, conflicts and patch mappings.
5. Calamares configuration pages and multi-account management.
6. Hardware/driver detection and kernel resolution.
7. ISO integration and end-to-end tests.
