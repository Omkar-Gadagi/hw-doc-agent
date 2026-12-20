"""Which source wins when several files give a value for the same field.

Precedence is per field category, not one global order: a product spec sheet is the
authority on product ratings, firmware config on firmware settings, and a component's
own datasheet on that component. Disagreements are never silently resolved: the
winner is shown, and the field is marked `conflict` for Gate 1.

Each project can override the order per category (stored in projects.settings and
edited in the UI); overrides apply from the next extraction.
"""

# category -> ordered file kinds, most authoritative first. "default" covers every
# category without its own entry.
Overrides = dict[str, list[str]]

DEFAULT_ORDER: tuple[str, ...] = (
    "manual",
    "spec_sheet",
    "bom",
    "pin_mapping",
    "firmware_config",
    "datasheet",
    "schematic",
    "existing_doc",
    "readme",
    "product_image",
    "pcb_image",
    "gerber",
    "other",
)

CATEGORY_ORDER: dict[str, tuple[str, ...]] = {
    "firmware": ("manual", "firmware_config", "spec_sheet", "readme", "existing_doc", "datasheet"),
    "interface": ("manual", "spec_sheet", "firmware_config", "datasheet", "existing_doc", "readme"),
    "component": ("manual", "datasheet", "spec_sheet", "existing_doc"),
}

# Categories shown in the precedence editor, with labels.
CATEGORIES: dict[str, str] = {
    "default": "Default (all other categories)",
    "product": "Product identity",
    "power": "Power",
    "interface": "Interfaces",
    "environmental": "Environmental",
    "mechanical": "Mechanical",
    "firmware": "Firmware",
    "component": "Component datasheets",
    "pins": "Pin assignments",
}

# File kinds an engineer can order ("manual" is always first: a Gate 1 edit wins).
ORDERABLE_KINDS: tuple[str, ...] = tuple(k for k in DEFAULT_ORDER if k != "manual")


def _complete(order: tuple[str, ...] | list[str]) -> list[str]:
    """Every orderable kind exactly once: the listed ones first, then the rest by default."""
    listed = [k for k in order if k in ORDERABLE_KINDS]
    return listed + [k for k in ORDERABLE_KINDS if k not in listed]


def default_order(category: str) -> list[str]:
    return _complete(CATEGORY_ORDER.get(category, DEFAULT_ORDER))


def effective_order(category: str, overrides: Overrides | None = None) -> list[str]:
    """The full order used for a category, after project overrides."""
    overrides = overrides or {}
    if category in overrides:
        return _complete(overrides[category])
    if category in CATEGORY_ORDER:
        return default_order(category)
    if "default" in overrides:
        return _complete(overrides["default"])
    return default_order(category)


def validate_overrides(raw: dict[str, list[str] | None]) -> Overrides:
    """Drop unknown categories/kinds, complete partial lists, and drop None (= reset)."""
    clean: Overrides = {}
    for category, order in raw.items():
        if category not in CATEGORIES:
            raise ValueError(f"Unknown category '{category}'")
        if order is None:
            continue
        unknown = [k for k in order if k not in ORDERABLE_KINDS]
        if unknown:
            raise ValueError(f"Unknown file kind(s): {', '.join(unknown)}")
        if len(set(order)) != len(order):
            raise ValueError(f"Duplicate file kinds in '{category}'")
        full = _complete(order)
        if full != default_order(category):
            clean[category] = full
    return clean


def rank(category: str, file_kind: str, overrides: Overrides | None = None) -> int:
    """Lower is more authoritative. Manual Gate 1 edits always rank first."""
    if file_kind == "manual":
        return -1
    order = effective_order(category, overrides)
    try:
        return order.index(file_kind)
    except ValueError:
        return 99
