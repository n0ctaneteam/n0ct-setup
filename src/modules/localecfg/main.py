#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# === This file is part of Calamares - <https://calamares.io> ===
#
#   SPDX-FileCopyrightText: 2014 Anke Boersma <demm@kaosx.us>
#   SPDX-FileCopyrightText: 2015 Philip Müller <philm@manjaro.org>
#   SPDX-FileCopyrightText: 2016 Teo Mrnjavac <teo@kde.org>
#   SPDX-FileCopyrightText: 2018 AlmAck <gluca86@gmail.com>
#   SPDX-FileCopyrightText: 2018-2019 Adriaan de Groot <groot@kde.org>
#   SPDX-License-Identifier: GPL-3.0-or-later
#
#   Calamares is Free Software: see the License-Identifier above.
#

import os
import re
import shutil
import sys
from pathlib import Path

import libcalamares

import gettext
_ = gettext.translation(
    "calamares-python",
    localedir=libcalamares.utils.gettext_path(),
    languages=libcalamares.utils.gettext_languages(),
    fallback=True,
).gettext


def pretty_name():
    return _("Configuring locales.")


RE_IS_COMMENT = re.compile(r"^ *#")
RE_TRAILING_COMMENT = re.compile(r"#.*$")
RE_REST_OF_LINE = re.compile(r"\s.*$")


def is_comment(line):
    """Return true when a locale.gen line is commented out."""
    return bool(RE_IS_COMMENT.match(line))


def extract_locale(line):
    """Return (locale identifier, uncommented locale.gen line)."""
    uncommented = RE_IS_COMMENT.sub("", line).strip()
    fields = RE_TRAILING_COMMENT.sub("", uncommented).strip().split()
    if len(fields) != 2:
        return "", uncommented
    return fields[0], uncommented


RE_UTF8_CHARMAP = re.compile(r"^utf[-_]?8$", re.IGNORECASE)


def locale_gen_key(locale_name, charmap):
    """Map locale.gen's identifier/charmap pair to its UTF-8 environment alias."""
    locale_name = locale_name.strip()
    if not RE_UTF8_CHARMAP.fullmatch(charmap.strip()):
        return locale_name

    modifier = locale_name.find("@")
    base = locale_name if modifier < 0 else locale_name[:modifier]
    suffix = "" if modifier < 0 else locale_name[modifier:]
    if re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
        base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
    elif not re.search(r"\.[A-Za-z0-9_-]+$", base):
        base += ".UTF-8"
    return base + suffix


def _supported_locale_lines(filename):
    """Read supported UTF-8 locales keyed by their exported environment spelling."""
    result = {}
    try:
        with open(filename, "r", encoding="utf-8", errors="replace") as supported:
            for raw_line in supported:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                fields = line.split()
                if len(fields) >= 2:
                    key = locale_gen_key(fields[0], fields[1])
                    result[key] = "{} {}".format(fields[0], fields[1])
    except FileNotFoundError:
        pass
    return result


def rewrite_locale_gen(
    srcfilename,
    destfilename,
    locale_conf,
    supported_filename=None,
):
    """Enable requested UTF-8 aliases using canonical locale.gen entries.

    Environment values may be named en_IN.UTF-8 even when the target's
    locale.gen/SUPPORTED database correctly names that locale as "en_IN UTF-8".
    """
    en_us_locale = "en_US.UTF-8"
    locale_values = {
        value.strip()
        for value in locale_conf.values()
        if isinstance(value, str) and value.strip() not in {"C", "POSIX"}
    }
    locale_values.add(en_us_locale)

    source_lines = []
    try:
        with open(srcfilename, "r", encoding="utf-8", errors="replace") as source:
            source_lines = source.readlines()
    except FileNotFoundError:
        pass

    supported_lines = (
        _supported_locale_lines(supported_filename)
        if supported_filename
        else {}
    )

    output_lines = []
    seen_locales = set()
    enabled_locales = {}

    for line in source_lines:
        locale, uncommented = extract_locale(line)
        fields = RE_TRAILING_COMMENT.sub("", uncommented).strip().split()
        key = locale_gen_key(locale, fields[1]) if len(fields) == 2 else ""

        if not is_comment(line):
            if key:
                seen_locales.add(key)
            output_lines.append(line)
            continue

        if key in locale_values:
            enabled_locales[key] = uncommented
        output_lines.append(line)

    for desired in sorted(locale_values):
        if desired in seen_locales:
            continue
        if desired in supported_lines:
            enabled_locales[desired] = supported_lines[desired]
        else:
            output_lines.append("# Missing from target locale database: {}\n".format(desired))

    for locale_key, line in sorted(enabled_locales.items()):
        if locale_key not in seen_locales:
            output_lines.append(line + "\n")
            seen_locales.add(locale_key)

    missing = sorted(locale for locale in locale_values if locale not in seen_locales)
    if en_us_locale in missing:
        raise RuntimeError(
            "The target system does not provide en_US UTF-8 in /usr/share/i18n/SUPPORTED "
            "or /etc/locale.gen."
        )

    target_directory = os.path.dirname(destfilename)
    if target_directory:
        os.makedirs(target_directory, exist_ok=True)
    with open(destfilename, "w", encoding="utf-8") as destination:
        destination.writelines(output_lines)

    return missing

def _default_locale_conf():
    return {
        "LANG": "en_US.UTF-8",
        "LC_NUMERIC": "en_US.UTF-8",
        "LC_TIME": "en_US.UTF-8",
        "LC_MONETARY": "en_US.UTF-8",
        "LC_PAPER": "en_US.UTF-8",
        "LC_NAME": "en_US.UTF-8",
        "LC_ADDRESS": "en_US.UTF-8",
        "LC_TELEPHONE": "en_US.UTF-8",
        "LC_MEASUREMENT": "en_US.UTF-8",
        "LC_IDENTIFICATION": "en_US.UTF-8",
    }


def _persist_locale_configuration(install_path, locale_conf):
    """Persist locale and timezone in the target N0ctOS system.json."""
    candidates = [
        Path("/usr/lib/n0ct-setup/python"),
        Path(__file__).resolve().parents[3] / "setup",
    ]
    for candidate in candidates:
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))

    try:
        from n0ct_setup.locale_settings import save_locale_settings
    except ImportError as error:
        raise RuntimeError(
            "The N0ctOS configuration backend is unavailable; cannot persist locale settings."
        ) from error

    region = libcalamares.globalstorage.value("locationRegion") or "Asia"
    zone = libcalamares.globalstorage.value("locationZone") or "Kolkata"
    return save_locale_settings(
        locale_conf,
        "{}/{}".format(region, zone),
        target_root=Path(install_path),
    )


def run():
    """Generate the selected target locales and write the target locale defaults."""
    locale_conf = libcalamares.globalstorage.value("localeConf")
    if not isinstance(locale_conf, dict) or not locale_conf:
        locale_conf = _default_locale_conf()
    else:
        locale_conf = dict(locale_conf)

    def with_utf8_suffix(value):
        value = value.strip()
        if value in {"C", "POSIX"}:
            return value
        modifier = value.find("@")
        base = value if modifier < 0 else value[:modifier]
        suffix = "" if modifier < 0 else value[modifier:]
        if re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
            base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
        elif not re.search(r"\.[A-Za-z0-9_-]+$", base):
            base += ".UTF-8"
        return base + suffix

    locale_conf = {
        key: with_utf8_suffix(value)
        for key, value in locale_conf.items()
        if isinstance(key, str) and isinstance(value, str) and value.strip()
    }
    lang = locale_conf.get("LANG")
    if not lang:
        lang = "en_US.UTF-8"
        locale_conf["LANG"] = lang

    # LC_ALL is a transient override and is not valid in /etc/locale.conf.
    # Drop it when loading older templates; LANG and LC_CTYPE carry UTF-8.
    locale_conf.pop("LC_ALL", None)
    locale_conf.setdefault("LC_CTYPE", lang)

    install_path = libcalamares.globalstorage.value("rootMountPoint")
    if not install_path:
        libcalamares.utils.warning(
            "rootMountPoint is empty, {!s}".format(install_path)
        )
        return (
            _("Configuration Error"),
            _("No root mount point is given for <pre>{!s}</pre> to use.").format("localecfg"),
        )

    install_path = os.path.abspath(install_path)

    # system.json is the desired-state source of truth. Save it before
    # generating or placing any target locale files so a later failure remains
    # repairable by the next N0ctOS initialization/reconciliation.
    try:
        saved = _persist_locale_configuration(install_path, locale_conf)
        libcalamares.utils.debug(
            "Saved authoritative N0ctOS locale/timezone settings to {!s} before deployment".format(
                saved["path"]
            )
        )
    except (OSError, RuntimeError, ValueError) as error:
        return (
            _("Locale configuration could not be saved"),
            _("N0ctOS could not save its desired locale/timezone settings before deployment: <pre>{!s}</pre>").format(error),
        )

    target_locale_gen = os.path.join(install_path, "etc", "locale.gen")
    target_locale_gen_bak = target_locale_gen + ".bak"
    target_locale_conf_path = os.path.join(install_path, "etc", "locale.conf")
    target_supported = os.path.join(
        install_path, "usr", "share", "i18n", "SUPPORTED"
    )
    target_etc_default_path = os.path.join(install_path, "etc", "default")

    if os.path.exists(target_locale_gen_bak):
        os.makedirs(os.path.dirname(target_locale_gen), exist_ok=True)
        shutil.copy2(target_locale_gen_bak, target_locale_gen)
        libcalamares.utils.debug(
            "Restored backup {!s} -> {!s}".format(
                target_locale_gen_bak, target_locale_gen
            )
        )

    try:
        missing = rewrite_locale_gen(
            target_locale_gen,
            target_locale_gen,
            locale_conf,
            supported_filename=target_supported,
        )
    except (OSError, RuntimeError) as error:
        return (
            _("Locale configuration failed"),
            _("Could not prepare UTF-8 locales for the target system: <pre>{!s}</pre>").format(error),
        )

    # Do not test /etc/locale.gen in the live installer: it says nothing about
    # the target root. Generate locales inside the target every time.
    locale_gen_status = libcalamares.utils.target_env_call(["locale-gen"])
    if locale_gen_status not in (0, None):
        return (
            _("Locale generation failed"),
            _("The target system's locale-gen command failed with exit status {!s}. "
              "The desired locale remains saved in system.json and can be reconciled on the next setup run.").format(locale_gen_status),
        )

    if missing:
        return (
            _("Locale configuration failed"),
            _("The requested locale(s) are not available in the target system's locale database: <pre>{!s}</pre>. "
              "The desired settings remain saved in system.json.").format(", ".join(missing)),
        )

    os.makedirs(os.path.dirname(target_locale_conf_path), exist_ok=True)
    with open(target_locale_conf_path, "w", encoding="utf-8") as locale_file:
        for key, value in locale_conf.items():
            locale_file.write("{!s}={!s}\n".format(key, value))
    libcalamares.utils.debug("{!s} done".format(target_locale_conf_path))

    if os.path.isdir(target_etc_default_path):
        default_locale_file = os.path.join(target_etc_default_path, "locale")
        with open(default_locale_file, "w", encoding="utf-8") as locale_file:
            for key, value in locale_conf.items():
                locale_file.write("{!s}={!s}\n".format(key, value))
        libcalamares.utils.debug("{!s} done".format(default_locale_file))

    return None
