from __future__ import annotations


OUTSOURCEABILITY_RULES = {
    'Idle Saudi Skilled Labor': 'Not Outsourceable',
    'Quarries Foreman': 'Partially Outsourceable',
    'Safety Officer': 'Partially Outsourceable',
    'Security Guard': 'Fully Outsourceable',
    'Quarries Supervisor': 'Partially Outsourceable',
    'Coordinator': 'Not Outsourceable',
    'Clerk': 'Partially Outsourceable',
    'Installation Supervisor': 'Partially Outsourceable',
    'Representative': 'Not Outsourceable',
    'Production Foreman': 'Partially Outsourceable',
    'Administration': 'Not Outsourceable',
    'Management': 'Not Outsourceable',
    'Engineer': 'Partially Outsourceable',
    'Surveyor': 'Not Outsourceable',
    'Factory Supervisor': 'Partially Outsourceable',
    'Installation Foreman': 'Partially Outsourceable',
    'Assistant': 'Not Outsourceable',
    'Draftsman': 'Not Outsourceable',
    'Installation Operator': 'Fully Outsourceable',
    'Controller': 'Partially Outsourceable',
    'Skilled Labor': 'Fully Outsourceable',
    'Labor': 'Fully Outsourceable',
    'Technician': 'Fully Outsourceable',
    'Factory Operator': 'Fully Outsourceable',
    'Installation Finisher': 'Fully Outsourceable',
    'Driver': 'Fully Outsourceable',
    'Factory Inspector': 'Not Outsourceable',
    'Factory Finisher': 'Fully Outsourceable',
    'Installation Technical Operator': 'Fully Outsourceable',
    'Time Keeper': 'Fully Outsourceable',
    'Quarries Operator': 'Fully Outsourceable',
    'Store Keeper': 'Fully Outsourceable',
    'Executive Management': 'Not Outsourceable',
    'Showroom Supervisor': 'Partially Outsourceable',
    'Geologist': 'Not Outsourceable',
    'Analyst': 'Not Outsourceable',
    'Factory Technical Operator': 'Fully Outsourceable',
    'Installation Inspector': 'Not Outsourceable',
    'Quarries Technical Operator': 'Fully Outsourceable',
}

MAXIMUM_RATIO_RULES = {
    'Quarries Foreman': '1:15',
    'Safety Officer': '1:50',
    'Quarries Supervisor': '1:10',
    'Installation Supervisor': '1:12',
    'Production Foreman': '1:15',
    'Factory Supervisor': '1:10',
    'Installation Foreman': '1:40',
    'Showroom Supervisor': '1:10',
}


# Job families whose in-house headcount is anchored to the current Head Office count.
# For these families the LP is capped so that all Head Office staff stay in-house and only
# the non-HQ portion can be outsourced. If the projected total drops below the HQ count,
# the family is fully in-house. See manpower_app.optimization.max_outsourced_allowed.
HQ_FIXED_INHOUSE_FAMILIES = frozenset({"Clerk", "Controller"})


_OUTSOURCEABILITY_VALUES = frozenset(
    {"Fully Outsourceable", "Partially Outsourceable", "Not Outsourceable"}
)


def get_outsourceability_rules(overrides=None):
    """Return the active outsourceability map: the built-in rules with the BU's overrides on top.

    A BU's Job Families sheet can define its own family names (each BU has its own professions),
    so an override for a family the built-in list doesn't know is kept too; it only matters when
    the payroll maps people to that family. Invalid values are dropped so a typo can't corrupt the
    rule set; an `overrides=None` call reproduces the built-in behaviour."""
    if not overrides:
        return dict(OUTSOURCEABILITY_RULES)
    merged = dict(OUTSOURCEABILITY_RULES)
    for family, value in overrides.items():
        if isinstance(family, str) and family.strip() and value in _OUTSOURCEABILITY_VALUES:
            merged[family.strip()] = value
    return merged


def get_maximum_ratio_rules(overrides=None):
    """Return the active max-ratio map, merging optional BU overrides. Any job family can have
    a ratio (with drivers in the BU configuration); the built-in ones cover the supervisor
    families. Overrides keep the 'N:M' string shape so ratios.py parses them unchanged."""
    if not overrides:
        return dict(MAXIMUM_RATIO_RULES)
    merged = dict(MAXIMUM_RATIO_RULES)
    for family, value in overrides.items():
        if isinstance(family, str) and family.strip() and isinstance(value, str) and ":" in value:
            merged[family.strip()] = value
    return merged
