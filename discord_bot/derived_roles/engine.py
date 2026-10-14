"""Pure rule engine for the derived roles cog.

The engine evaluates state-based invariants over a member's role set:

- ``implies``: has trigger -> must have target (target is auto-added)
- ``requires``: lacks trigger -> must lack target (target is auto-removed)
- ``incompatible``: has trigger -> must lack target (target is auto-removed)

Exclusive groups hold roles that cannot be held together: a member keeps at
most one role per group. The role that stays is, in order, one a rule grants,
one just gained in the triggering event, or the first listed in the group.

Rules are applied in passes until the role set is stable, so one rule's
effect can trigger another (cascade). ``MAX_PASSES`` bounds pathological
configurations that would otherwise oscillate.
"""

import logging
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)

# Upper bound on cascade evaluation passes. Valid configurations converge in
# a handful of passes; this only guards against oscillating rule sets.
MAX_PASSES = 10


class RuleType(StrEnum):
    """Types of derived role rules."""

    IMPLIES = "implies"  # Has trigger -> must have target
    REQUIRES = "requires"  # Lacks trigger -> must lack target
    INCOMPATIBLE = "incompatible"  # Has trigger -> must lack target


def parse_rule(rule: dict[str, Any]) -> tuple[int, RuleType, int] | None:
    """Parse a rule row from the config table.

    Args:
        rule (dict[str, Any]): Raw rule row with trigger_role, rule_type, target_role

    Returns:
        tuple[int, RuleType, int] | None: (trigger_id, rule_type, target_id),
            or None if the row is malformed
    """
    try:
        trigger = int(rule["trigger_role"])
        target = int(rule["target_role"])
        rule_type = RuleType(rule["rule_type"])
    except KeyError, TypeError, ValueError:
        return None
    return (trigger, rule_type, target)


def parse_groups(rows: list[dict[str, Any]]) -> list[list[int]]:
    """Parse the exclusive group rows into role lists, in the order they are listed.

    Group names are compared trimmed and case-insensitively; rows without a
    name or with a malformed role are ignored.

    Args:
        rows (list[dict[str, Any]]): Raw rows with ``group`` and ``role``

    Returns:
        list[list[int]]: Role IDs of each group, groups and roles in listing order
    """
    groups: dict[str, list[int]] = {}
    for row in rows:
        name = str(row.get("group") or "").strip().lower()
        try:
            role = int(row["role"])
        except KeyError, TypeError, ValueError:
            continue
        if name and role not in groups.setdefault(name, []):
            groups[name].append(role)
    return [roles for roles in groups.values() if len(roles) > 1]


def _rule_changes(
    *, parsed: list[tuple[int, RuleType, int]], current: set[int]
) -> tuple[set[int], set[int]]:
    """One evaluation pass of the rules over a role set.

    Args:
        parsed (list[tuple[int, RuleType, int]]): Parsed rules
        current (set[int]): Simulated role set

    Returns:
        tuple[set[int], set[int]]: (adds, removes) wanted by the rules
    """
    adds: set[int] = set()
    removes: set[int] = set()
    for trigger, rule_type, target in parsed:
        if rule_type == RuleType.IMPLIES:
            if trigger in current and target not in current:
                adds.add(target)
        elif rule_type == RuleType.REQUIRES:
            if target in current and trigger not in current:
                removes.add(target)
        elif rule_type == RuleType.INCOMPATIBLE:
            if trigger in current and target in current:
                removes.add(target)
    return adds, removes


def _group_losers(
    *,
    groups: list[list[int]],
    parsed: list[tuple[int, RuleType, int]],
    current: set[int],
    gained: set[int],
) -> set[int]:
    """Roles to drop so the member keeps at most one role per exclusive group.

    The role kept is the first, in group order, of those a rule grants; else
    of those just gained; else of those held.

    Args:
        groups (list[list[int]]): Exclusive groups in listing order
        parsed (list[tuple[int, RuleType, int]]): Parsed rules
        current (set[int]): Simulated role set
        gained (set[int]): Roles gained in the triggering event

    Returns:
        set[int]: Roles to remove
    """
    granted = {
        target
        for trigger, rule_type, target in parsed
        if rule_type == RuleType.IMPLIES and trigger in current
    }
    losers: set[int] = set()
    for group in groups:
        held = [role for role in group if role in current]
        if len(held) < 2:
            continue
        preferred = (
            [role for role in held if role in granted]
            or [role for role in held if role in gained]
            or held
        )
        losers.update(role for role in held if role != preferred[0])
    return losers


def compute_role_changes(
    *,
    member_role_ids: set[int],
    rules: list[dict[str, Any]],
    exclusive_groups: list[dict[str, Any]] | None = None,
    gained: set[int] | None = None,
) -> tuple[set[int], set[int]]:
    """Compute the role changes needed to satisfy all rule invariants.

    Evaluates rules in passes until the simulated role set is stable or the
    pass limit is reached. When one rule adds a role and another removes it
    in the same pass, removal wins; a role dropped by an exclusive group is
    not added back by the rules in the same evaluation.

    Args:
        member_role_ids (set[int]): Current role IDs of the member
        rules (list[dict[str, Any]]): Rule rows from configuration
        exclusive_groups (list[dict[str, Any]] | None): Exclusive group rows from configuration
        gained (set[int] | None): Roles gained in the triggering event, None for sweeps

    Returns:
        tuple[set[int], set[int]]: (roles_to_add, roles_to_remove) as new sets;
            the input set is never mutated
    """
    parsed = [p for p in (parse_rule(rule) for rule in rules) if p is not None]
    groups = parse_groups(exclusive_groups or [])
    recent = gained or set()
    current = set(member_role_ids)
    dropped: set[int] = set()

    for _ in range(MAX_PASSES):
        adds, removes = _rule_changes(parsed=parsed, current=current)
        # Conflict resolution: removal wins over addition in the same pass
        following = (current | (adds - removes - dropped)) - removes
        losers = _group_losers(groups=groups, parsed=parsed, current=following, gained=recent)
        dropped |= losers
        following -= losers

        if following == current:
            break
        current = following

    to_add = current - member_role_ids
    to_remove = member_role_ids - current
    return to_add, to_remove
