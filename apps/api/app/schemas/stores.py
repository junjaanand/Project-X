"""Store configuration contract, module dependency validation, and onboarding schemas."""

import re
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

StorePresetType = Literal["kirana", "restaurant", "medical"]
LayoutType = Literal["counter_grid", "table_floor", "counter_search", "counter_quick"]
RegistrationType = Literal["regular", "composition", "unregistered"]


class ModuleFlags(BaseModel):
    table_kot: bool = False
    recipe_deduction: bool = False
    batch_expiry: bool = False
    unit_splitting: bool = False
    hostel_wallet: bool = False
    udhaar_credit: bool = True
    vision_checkout: bool = False
    supplier_bill_scan: bool = False
    owner_ai_copilot: bool = False


class BillingConfig(BaseModel):
    gst_enabled: bool = True
    gst_mode: Literal["inclusive", "exclusive"] = "exclusive"
    default_state_code: str = Field(default="27", min_length=2, max_length=4)
    invoice_prefix: str = Field(default="INV", min_length=1, max_length=6)
    round_off_enabled: bool = True
    allow_negative_stock: bool = False
    receipt_format: Literal["thermal_58mm", "thermal_80mm", "a4_pdf"] = "thermal_80mm"
    service_charge_percent: str = "0.00"
    service_charge_tax_rate_percent: str = "5.00"

    @model_validator(mode="after")
    def _validate_billing(self) -> "BillingConfig":
        self.invoice_prefix = self.invoice_prefix.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{1,6}", self.invoice_prefix):
            raise ValueError("invoice_prefix must be 1 to 6 uppercase letters or digits.")
        try:
            sc = Decimal(self.service_charge_percent)
        except Exception as exc:
            raise ValueError("service_charge_percent must be a valid decimal string.") from exc
        if sc < Decimal("0") or sc > Decimal("25"):
            raise ValueError("service_charge_percent must be between 0.00 and 25.00.")
        self.service_charge_percent = f"{sc:.2f}"
        try:
            sc_tax = Decimal(self.service_charge_tax_rate_percent)
        except Exception as exc:
            raise ValueError(
                "service_charge_tax_rate_percent must be a valid decimal string."
            ) from exc
        if sc_tax < Decimal("0") or sc_tax > Decimal("28"):
            raise ValueError("service_charge_tax_rate_percent must be between 0.00 and 28.00.")
        self.service_charge_tax_rate_percent = f"{sc_tax:.2f}"
        return self


class UiConfig(BaseModel):
    language: Literal["en", "hi", "mr"] = "en"
    currency_symbol: str = "₹"
    quick_buttons: list[str] = []
    kitchen_stations: list[str] = []


class StoreConfigPayload(BaseModel):
    store_type: StorePresetType = "kirana"
    layout: LayoutType = "counter_grid"
    modules: ModuleFlags = Field(default_factory=ModuleFlags)
    billing: BillingConfig = Field(default_factory=BillingConfig)
    ui: UiConfig = Field(default_factory=UiConfig)

    @model_validator(mode="after")
    def _validate_module_dependencies(self) -> "StoreConfigPayload":
        from app.core.module_rules import validate_module_config

        validate_module_config(
            layout=self.layout,
            modules_dict=self.modules.model_dump(),
            service_charge_percent=Decimal(self.billing.service_charge_percent),
        )
        return self


class OnboardStoreRequest(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    legal_name: str | None = Field(default=None, max_length=200)
    registration_type: RegistrationType = "regular"
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str = Field(default="27", min_length=2, max_length=4)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)
    upi_vpa: str | None = Field(default=None, max_length=120)
    preset: StorePresetType = "kirana"
    modules: ModuleFlags | None = None
    gst_mode: Literal["inclusive", "exclusive"] | None = None
    receipt_format: Literal["thermal_58mm", "thermal_80mm", "a4_pdf"] | None = None
    invoice_prefix: str | None = Field(default=None, max_length=6)
    service_charge_percent: str = "0.00"
    service_charge_tax_rate_percent: str = "5.00"
    initial_table_count: int = Field(default=6, ge=0, le=50)
    device_name: str = Field(default="Counter 1", max_length=120)
    owner_pin: str | None = Field(default=None, pattern=r"^\d{4}$")
    load_demo_catalog: bool = False

    @model_validator(mode="after")
    def _validate_gstin_and_modules(self) -> "OnboardStoreRequest":
        if self.gstin is not None:
            self.gstin = self.gstin.strip().upper() or None
        if self.gstin and not re.fullmatch(r"[0-9A-Z]{15}", self.gstin):
            raise ValueError("GSTIN must be 15 alphanumeric characters.")
        if self.registration_type == "unregistered" and self.gstin:
            raise ValueError("Unregistered stores should not specify a GSTIN.")

        # Validate cross-field module & billing dependencies at request validation time (422)
        if self.modules is not None:
            if self.modules.hostel_wallet and self.modules.table_kot:
                raise ValueError("Modules 'hostel_wallet' and 'table_kot' cannot both be enabled.")
            table_kot_on = self.modules.table_kot
        else:
            table_kot_on = self.preset == "restaurant"

        try:
            sc = Decimal(self.service_charge_percent)
        except Exception as exc:
            raise ValueError("service_charge_percent must be a valid decimal string.") from exc
        if sc < Decimal("0") or sc > Decimal("25"):
            raise ValueError("service_charge_percent must be between 0.00 and 25.00.")
        if sc > Decimal("0") and not table_kot_on:
            raise ValueError("Non-zero service_charge_percent requires 'table_kot' to be enabled.")

        if self.invoice_prefix is not None:
            prefix = self.invoice_prefix.strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{1,6}", prefix):
                raise ValueError("invoice_prefix must be 1 to 6 uppercase letters or digits.")
            self.invoice_prefix = prefix
        return self


class SeededSummary(BaseModel):
    units_count: int
    tax_slabs_count: int
    invoice_counters_count: int
    floor_tables_count: int
    financial_year: str
    primary_doc_type: str


class OnboardStoreResponse(BaseModel):
    store_id: UUID
    store_name: str
    registration_type: str
    device_id: UUID
    device_code: str
    access_token: str
    expires_in: int
    config: StoreConfigPayload
    seeded: SeededSummary


class DemoSuiteStoreSummary(BaseModel):
    store_id: UUID
    name: str
    preset: StorePresetType
    layout: LayoutType
    invoices_created: int
    kots_created: int
    created_fresh: bool


class SeedDemoSuiteResponse(BaseModel):
    active_store_id: UUID
    access_token: str
    expires_in: int
    stores_seeded: list[DemoSuiteStoreSummary]
    all_stores: list[dict[str, object]]


class ActiveStoreDetailsResponse(BaseModel):
    store_id: UUID
    name: str
    legal_name: str | None
    registration_type: str
    gstin: str | None
    state_code: str
    upi_vpa: str | None
    role: str
    device_id: UUID | None
    config: StoreConfigPayload
    seeded: SeededSummary


class UpdateStoreConfigRequest(BaseModel):
    config: StoreConfigPayload
    seed_tables_if_empty: int = Field(default=6, ge=0, le=50)
    load_demo_catalog: bool = False
