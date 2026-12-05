#!/usr/bin/env bash
set -Eeuo pipefail

# Build the current working tree into an Arch package. By default, ask before
# installing it. Pass -i to install automatically after a successful build.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd -P)"
PKGBUILD_SOURCE="${REPO_ROOT}/packaging/arch/PKGBUILD"
OUTPUT_DIR="${REPO_ROOT}/dist"
INSTALL_NOW=false

usage() {
    cat <<'EOF'
Usage: scripts/build-package.sh [-i]

Options:
  -i, --install   Install the newly built package without asking for confirmation.
  -h, --help      Show this help.

The build itself always runs as the current non-root user. The resulting
Arch package is written to ./dist/. Without -i, the script asks once whether
to install that package with pacman.
EOF
}

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

while (($#)); do
    case "$1" in
        -i|--install)
            INSTALL_NOW=true
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage >&2
            die "unknown option: $1"
            ;;
    esac
    shift
done

[[ "${EUID}" -ne 0 ]] || die "do not run this script as root; makepkg must run as a regular user"
[[ -f "${PKGBUILD_SOURCE}" ]] || die "PKGBUILD not found: ${PKGBUILD_SOURCE}"

for command in makepkg tar; do
    command -v "${command}" >/dev/null 2>&1 || die "required build tool is missing: ${command}"
done

pkgver="$(sed -n 's/^pkgver=//p' "${PKGBUILD_SOURCE}" | head -n1 | tr -d "\"'[:space:]")"
pkgrel="$(sed -n 's/^pkgrel=//p' "${PKGBUILD_SOURCE}" | head -n1 | tr -d "\"'[:space:]")"
[[ -n "${pkgver}" && -n "${pkgrel}" ]] || die "could not read pkgver/pkgrel from PKGBUILD"

# Never allow a previous build to masquerade as the current package.
rm -rf -- "${OUTPUT_DIR}"
mkdir -p "${OUTPUT_DIR}"
workdir="$(mktemp -d "${TMPDIR:-/tmp}/n0ct-setup-package.XXXXXX")"
cleanup() {
    rm -rf -- "${workdir}"
}
trap cleanup EXIT

cp -- "${PKGBUILD_SOURCE}" "${workdir}/PKGBUILD"

source_archive="${workdir}/n0ct-setup-${pkgver}.tar.gz"
printf '\n==> Creating a source snapshot from the current working tree\n'
tar \
    --exclude='./.git' \
    --exclude='./build' \
    --exclude='./build-*' \
    --exclude='./dist' \
    --exclude='./.cache' \
    --exclude='./*.pkg.tar.zst' \
    -C "${REPO_ROOT}" \
    -czf "${source_archive}" \
    --transform='s,^\./,n0ct-setup/,' \
    .

printf '\n==> Building n0ct-setup Arch package\n'
(
    cd -- "${workdir}"
    PKGDEST="${OUTPUT_DIR}" makepkg \
        --syncdeps \
        --cleanbuild \
        --clean \
        --force \
        --noconfirm
)

# makepkg can emit a separate debug-symbol package. Keep dist/ focused on
# the installable application package that local users and CI will test.
find "${OUTPUT_DIR}" -maxdepth 1 -type f \
    -name "n0ct-setup-debug-*.pkg.tar.zst" \
    -delete

package_file="${OUTPUT_DIR}/n0ct-setup-${pkgver}-${pkgrel}-$(uname -m).pkg.tar.zst"
[[ -f "${package_file}" ]] || {
    package_file="$(find "${OUTPUT_DIR}" -maxdepth 1 -type f \
        -name "n0ct-setup-${pkgver}-${pkgrel}-*.pkg.tar.zst" \
        -printf '%T@ %p\n' | sort -nr | head -n1 | cut -d' ' -f2-)"
}
[[ -n "${package_file}" && -f "${package_file}" ]] || die "makepkg finished, but the package artifact was not found"

printf '\n==> Package built successfully\n  %s\n' "${package_file}"

if [[ "${INSTALL_NOW}" != true ]]; then
    if [[ ! -t 0 ]]; then
        printf 'Non-interactive session: leaving package uninstalled.\n'
        exit 0
    fi

    printf '\nInstall this package now? [y/N] '
    read -r answer
    case "${answer}" in
        y|Y|yes|YES)
            ;;
        *)
            printf 'Package left at:\n  %s\n' "${package_file}"
            exit 0
            ;;
    esac
fi

command -v sudo >/dev/null 2>&1 || die "sudo is required to install the package"
command -v pacman >/dev/null 2>&1 || die "pacman is required to install the package"

printf '\n==> Installing package\n'
sudo pacman -U "${package_file}"
printf '\n==> Installation complete\n'
