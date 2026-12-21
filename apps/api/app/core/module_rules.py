"""Declarative module manifest, dependency validation, and StoreConfig rule helpers."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ModuleRuleSpec:
    id: str
    label: str
    description: str
    category: str
    requires_modules: tuple[str, ...] = ()
    conflicts_modules: tuple[str, ...] = ()
    requires_layouts: tuple[str, ...] = ()
    recommended_presets: tuple[str, ...] = ()


MODULE_MANIFEST: tuple[ModuleRuleSpec, ...] = (
    ModuleRuleSpec(
        id="table_kot",
        label="Tables & Kitchen KOT",
        description="Floor table map, multi-round KOT dispatch, and live KDS kitchen board.",
        category="operations",
        conflicts_modules=("hostel_wallet", "vision_checkout"),
        requires_layouts=("table_floor",),
        recommended_presets=("restaurant",),
    ),
    ModuleRuleSpec(
        id="recipe_deduction",
        label="Recipe Ingredient Deduction",
        description="Auto-deduct BOM/recipe raw ingredients from stock_ledger on billing.",
        category="inventory",
        recommended_presets=("restaurant",),
    ),
    ModuleRuleSpec(
        id="batch_expiry",
        label="Batch & FEFO Expiry Tracking",
        description="Track pharma/FMCG batch numbers, expiry alerts, and FEFO lot selection.",
        category="inventory",
        recommended_presets=("medical",),
    ),
    ModuleRuleSpec(
        id="unit_splitting",
        label="Unit Splitting & Conversion",
        description="Sell in kg/g or strip/tablet with automatic base-unit conversion.",
        category="inventory",
        recommended_presets=("kirana", "medical"),
    ),
    ModuleRuleSpec(
        id="hostel_wallet",
        label="Hostel Student Wallet",
        description="Prepaid campus/canteen balances, room lookup, and monthly credit caps.",
        category="credit",
        conflicts_modules=("table_kot",),
        recommended_presets=("kirana",),
    ),
    ModuleRuleSpec(
        id="udhaar_credit",
        label="Customer Khata / Udhaar",
        description="Party credit ledgers, monthly limits, partial collections, and UPI links.",
        category="credit",
        recommended_presets=("kirana", "restaurant", "medical"),
    ),
    ModuleRuleSpec(
        id="vision_checkout",
        label="Camera Photo-to-Cart (AI)",
        description="Identify counter items by camera snap against store product embeddings.",
        category="ai",
        conflicts_modules=("table_kot",),
        recommended_presets=("kirana",),
    ),
    ModuleRuleSpec(
        id="supplier_bill_scan",
        label="Supplier Bill Scan (OCR)",
        description="Parse distributor paper bills into editable purchase restock drafts.",
        category="ai",
        recommended_presets=("kirana", "restaurant", "medical"),
    ),
    ModuleRuleSpec(
        id="owner_ai_copilot",
        label="Owner AI Copilot",
        description="Natural-language sales & low-stock insights over read-only store views.",
        category="ai",
        recommended_presets=("kirana", "restaurant", "medical"),
    ),
)

_MANIFEST_BY_ID: dict[str, ModuleRuleSpec] = {spec.id: spec for spec in MODULE_MANIFEST}


def validate_module_config(
    *,
    layout: str,
    modules_dict: dict[str, bool],
    service_charge_percent: Decimal,
) -> None:
    """Enforce manifest `requires` / `conflicts` and billing dependencies."""
    if modules_dict.get("table_kot") and layout != "table_floor":
        raise ValueError("Module 'table_kot' requires layout 'table_floor'.")

    if modules_dict.get("table_kot") and modules_dict.get("hostel_wallet"):
        raise ValueError("Modules 'hostel_wallet' and 'table_kot' cannot both be enabled.")

    for mod_id, enabled in modules_dict.items():
        if not enabled:
            continue
        spec = _MANIFEST_BY_ID.get(mod_id)
        if spec is None:
            continue
        if spec.requires_layouts and layout not in spec.requires_layouts:
            allowed = ", ".join(spec.requires_layouts)
            raise ValueError(f"Module '{mod_id}' requires layout: {allowed}.")
        for req_mod in spec.requires_modules:
            if not modules_dict.get(req_mod, False):
                raise ValueError(f"Module '{mod_id}' requires '{req_mod}' to be enabled.")
        for conf_mod in spec.conflicts_modules:
            if modules_dict.get(conf_mod, False):
                raise ValueError(f"Modules '{mod_id}' and '{conf_mod}' cannot both be enabled.")

    if service_charge_percent > Decimal("0") and not modules_dict.get("table_kot", False):
        raise ValueError("Non-zero service_charge_percent requires 'table_kot' to be enabled.")
