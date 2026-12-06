"""Which source wins when several files give a value for the same field.

Precedence is per field category, not one global order: a product spec sheet is the
authority on product ratings, firmware config on firmware settings, and a component's
own datasheet on that component. Disagreements are never silently resolved: the
winner is shown, and the field is marked `conflict` for Gate 1.
"""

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
    "other",
)

CATEGORY_ORDER: dict[str, tuple[str, ...]] = {
    "firmware": ("manual", "firmware_config", "spec_sheet", "readme", "existing_doc", "datasheet"),
    "interface": ("manual", "spec_sheet", "firmware_config", "datasheet", "existing_doc", "readme"),
    "component": ("manual", "datasheet", "spec_sheet", "existing_doc"),
}


def rank(category: str, file_kind: str) -> int:
    """Lower is more authoritative."""
    order = CATEGORY_ORDER.get(category, DEFAULT_ORDER)
    try:
        return order.index(file_kind)
    except ValueError:
        return len(order) + DEFAULT_ORDER.index(file_kind) if file_kind in DEFAULT_ORDER else 99
