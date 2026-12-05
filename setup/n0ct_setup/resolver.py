"""Resolve declarative domain requirements into an ordered patch batch.

Catalog expressions are data only: they reference other catalog options and
YAML patch files. Package operations and execution remain owned by n0ct-patch.
"""
from collections import OrderedDict
from pathlib import PurePosixPath

from .catalog import CONFIG


_SINGLE_SELECTION_MODES = {"single", "policy", "automatic-or-manual"}


def _as_list(value, field: str, option_ref: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ValueError(f"{option_ref}.{field} must be a list of non-empty option references")
    if len(value) != len(set(value)):
        raise ValueError(f"{option_ref}.{field} contains duplicate references")
    return value


def _definition(reference: str, catalog: dict) -> tuple[str, str, dict]:
    if not isinstance(reference, str) or "." not in reference:
        raise ValueError(f"invalid option reference {reference!r}; expected domain.option")
    domain, identifier = reference.split(".", 1)
    if not domain or not identifier or "." in identifier:
        raise ValueError(f"invalid option reference {reference!r}; expected domain.option")
    try:
        domain_definition = catalog["domains"][domain]
        option = domain_definition["options"][identifier]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"unknown catalog option reference: {reference}") from exc
    if domain_definition.get("scope") != "system":
        raise ValueError(f"{reference} is not a system-scoped option")
    return domain, identifier, option


def _references(reference: str, option: dict, field: str, catalog: dict) -> list[str]:
    values = _as_list(option.get(field, []), field, reference)
    for value in values:
        _definition(value, catalog)
    return values


def _patch_files(reference: str, option: dict, action: str) -> list[str]:
    mapping = option.get("patches", {})
    if not isinstance(mapping, dict):
        raise ValueError(f"{reference}.patches must be an object")
    unknown = set(mapping) - {"add", "remove"}
    if unknown:
        raise ValueError(f"{reference}.patches contains unsupported action(s): {', '.join(sorted(unknown))}")

    files = _as_list(mapping.get(action, []), f"patches.{action}", reference)
    for filename in files:
        path = PurePosixPath(filename)
        if path.is_absolute() or not filename.strip() or ".." in path.parts or filename in {".", "./"}:
            raise ValueError(
                f"{reference}.patches.{action} must contain paths relative to the N0ctOS patches directory"
            )
    return files


def _normalize_selection_map(value: dict, action: str, catalog: dict) -> OrderedDict:
    if not isinstance(value, dict):
        raise ValueError(f"system.{action} must be an object")
    result = OrderedDict()
    for domain, identifiers in value.items():
        if domain not in catalog.get("domains", {}):
            raise ValueError(f"unknown domain in system.{action}: {domain}")
        definition = catalog["domains"][domain]
        if definition.get("scope") != "system":
            raise ValueError(f"system.{action}.{domain} is not a system-scoped domain")
        if not isinstance(identifiers, list) or any(not isinstance(item, str) or not item for item in identifiers):
            raise ValueError(f"system.{action}.{domain} must be an array of non-empty option IDs")
        if len(identifiers) != len(set(identifiers)):
            raise ValueError(f"system.{action}.{domain} contains duplicate option IDs")
        for identifier in identifiers:
            _definition(f"{domain}.{identifier}", catalog)
        result[domain] = list(identifiers)
    return result


def _map_to_refs(selection: dict) -> list[str]:
    return [f"{domain}.{identifier}" for domain, identifiers in selection.items() for identifier in identifiers]


def _selection_from_refs(references: list[str], catalog: dict) -> OrderedDict:
    result = OrderedDict()
    for reference in references:
        domain, identifier, _ = _definition(reference, catalog)
        result.setdefault(domain, [])
        if identifier not in result[domain]:
            result[domain].append(identifier)
    return result


def resolve_selections(
    additions: dict,
    removals: dict,
    installed: dict | None = None,
    catalog: dict = CONFIG,
) -> dict:
    """Expand dependencies, reject invalid final states and order patch files.

    Dependencies are automatically added only when they are not already
    installed. Removals are always explicit; a dependency cannot be removed
    while an installed or newly selected option still requires it.
    """
    additions = _normalize_selection_map(additions or {}, "add", catalog)
    removals = _normalize_selection_map(removals or {}, "remove", catalog)
    installed = installed or {}

    add_refs = _map_to_refs(additions)
    remove_refs = _map_to_refs(removals)
    requested_add = set(add_refs)
    requested_remove = set(remove_refs)
    overlap = requested_add & requested_remove
    if overlap:
        raise ValueError(
            "the same option cannot be added and removed in one operation: "
            + ", ".join(sorted(overlap))
        )

    installed_refs = set()
    for domain, identifiers in installed.items():
        if domain not in catalog.get("domains", {}):
            continue
        for identifier in identifiers:
            if isinstance(identifier, str) and identifier:
                installed_refs.add(f"{domain}.{identifier}")

    add_order: list[str] = []
    visiting: list[str] = []
    visited: set[str] = set()

    def visit_add(reference: str) -> None:
        if reference in visiting:
            cycle = visiting[visiting.index(reference):] + [reference]
            raise ValueError("catalog dependency cycle: " + " -> ".join(cycle))
        if reference in visited:
            return
        _, _, option = _definition(reference, catalog)
        visiting.append(reference)
        for dependency in _references(reference, option, "requires", catalog):
            if dependency in requested_remove:
                raise ValueError(
                    f"{reference} requires {dependency}, but that option is explicitly being removed"
                )
            visit_add(dependency)
        visiting.pop()
        visited.add(reference)
        if reference not in installed_refs and reference not in requested_remove:
            add_order.append(reference)

    for reference in add_refs:
        visit_add(reference)

    # A dependency may only be removed when every installed dependent is also
    # explicitly removed. This avoids silently leaving broken configurations.
    for reference in sorted(requested_remove):
        if reference not in installed_refs:
            continue
        for installed_reference in sorted(installed_refs - requested_remove):
            try:
                _, _, dependent = _definition(installed_reference, catalog)
            except ValueError:
                # Preserve legacy selections that are no longer in the catalog.
                continue
            if reference in _references(installed_reference, dependent, "requires", catalog):
                raise ValueError(
                    f"cannot remove {reference}; installed option {installed_reference} still requires it"
                )

    # Remove dependents before dependencies. This is a reverse topological
    # ordering of the explicitly requested removal set.
    remove_order: list[str] = []
    remove_visiting: set[str] = set()
    remove_visited: set[str] = set()

    def visit_remove(reference: str) -> None:
        if reference in remove_visiting:
            raise ValueError(f"catalog dependency cycle involving {reference}")
        if reference in remove_visited:
            return
        remove_visiting.add(reference)
        for candidate in remove_refs:
            _, _, candidate_option = _definition(candidate, catalog)
            if reference in _references(candidate, candidate_option, "requires", catalog):
                visit_remove(candidate)
        remove_visiting.remove(reference)
        remove_visited.add(reference)
        if reference in installed_refs:
            remove_order.append(reference)

    for reference in remove_refs:
        visit_remove(reference)

    final_refs = (installed_refs - requested_remove) | set(add_order)

    # Conflicts are checked against the complete resulting selection, but an
    # unrelated legacy conflict does not block an otherwise independent edit.
    for reference in add_order:
        _, _, option = _definition(reference, catalog)
        for conflict in _references(reference, option, "conflicts", catalog):
            if conflict in final_refs:
                raise ValueError(f"{reference} conflicts with selected option {conflict}")
        for other in sorted(final_refs):
            if other == reference:
                continue
            try:
                _, _, other_option = _definition(other, catalog)
            except ValueError:
                # Ignore legacy selections whose option definitions were
                # removed from a newer catalog; preserve them in system state.
                continue
            if reference in _references(other, other_option, "conflicts", catalog):
                raise ValueError(f"{other} conflicts with selected option {reference}")

    touched_domains = {
        reference.split(".", 1)[0]
        for reference in requested_add | requested_remove | set(add_order)
    }
    for domain in sorted(touched_domains):
        mode = catalog["domains"][domain].get("selection", "multiple")
        if mode in _SINGLE_SELECTION_MODES:
            count = sum(1 for reference in final_refs if reference.startswith(domain + "."))
            if count > 1:
                raise ValueError(
                    f"domain {domain!r} allows one selection, but the resulting configuration contains {count}"
                )

    # Shared resources (for example VS Code or Zed) may be selected from
    # several environment profiles. Their package patch is installed once and
    # remains installed until the final selected owner is removed.
    def shared_id(reference: str) -> str | None:
        try:
            _, _, option = _definition(reference, catalog)
        except ValueError:
            return None
        value = option.get("shared_id")
        return value if isinstance(value, str) and value else None

    retained_refs = (installed_refs - requested_remove) | set(add_order)
    retained_shared = {
        value for reference in retained_refs
        if (value := shared_id(reference)) is not None
    }
    installed_shared = {
        value for reference in installed_refs
        if (value := shared_id(reference)) is not None
    }

    # Keep dependency order when adding; reverse it when removing. Each YAML
    # patch is run once per action, in the same batch delegated to n0ct-patch.
    # Do not re-add an already installed shared resource, and do not remove it
    # while at least one remaining selection still owns it.
    ordered_patches = []
    for action, references in (("remove", remove_order), ("add", add_order)):
        seen = set()
        for reference in references:
            _, _, option = _definition(reference, catalog)
            resource = shared_id(reference)
            if action == "remove" and resource in retained_shared:
                continue
            if action == "add" and resource in installed_shared:
                continue
            for filename in _patch_files(reference, option, action):
                if filename not in seen:
                    ordered_patches.append(filename)
                    seen.add(filename)

    return {
        "add": _selection_from_refs(add_order, catalog),
        "remove": _selection_from_refs(remove_order, catalog),
        "patches": ordered_patches,
        "add_order": add_order,
        "remove_order": remove_order,
    }
