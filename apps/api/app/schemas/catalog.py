"""Pydantic schemas for catalog, units, conversions, HSN master, recipes, and CSV import."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class UnitOut(BaseModel):
    id: UUID
    code: str
    name: str
    allow_decimal: bool


class TaxSlabOut(BaseModel):
    id: UUID
    name: str
    rate_percent: Decimal
    is_active: bool
    effective_from: date
    effective_to: date | None


class HsnLookupOut(BaseModel):
    hsn_code: str
    description: str
    rate_percent: Decimal
    category_hint: str
    effective_from: date
    matching_tax_slab_id: UUID | None = None


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    sort_order: int = 0


class CategoryOut(BaseModel):
    id: UUID
    name: str
    sort_order: int


class UnitConversionCreate(BaseModel):
    product_id: UUID | None = None
    from_unit_id: UUID
    to_unit_id: UUID
    multiplier: Decimal = Field(gt=Decimal("0"))

    @model_validator(mode="after")
    def _distinct_units(self) -> "UnitConversionCreate":
        if self.from_unit_id == self.to_unit_id:
            raise ValueError("from_unit_id and to_unit_id must be different.")
        return self


class UnitConversionOut(BaseModel):
    id: UUID
    product_id: UUID | None
    from_unit_id: UUID
    from_unit_code: str
    to_unit_id: UUID
    to_unit_code: str
    multiplier: Decimal


class RecipeItemInput(BaseModel):
    ingredient_product_id: UUID
    qty_in_base_unit: Decimal = Field(gt=Decimal("0"))


class RecipeUpsertRequest(BaseModel):
    yield_qty_base: Decimal = Field(default=Decimal("1.0000"), gt=Decimal("0"))
    notes: str | None = Field(default=None, max_length=240)
    items: list[RecipeItemInput] = Field(min_length=1)


class RecipeItemOut(BaseModel):
    id: UUID
    ingredient_product_id: UUID
    ingredient_name: str
    ingredient_base_unit_code: str
    qty_in_base_unit: Decimal


class RecipeOut(BaseModel):
    id: UUID
    finished_product_id: UUID
    yield_qty_base: Decimal
    notes: str | None
    items: list[RecipeItemOut]


class ProductCreate(BaseModel):
    category_id: UUID | None = None
    sku: str | None = Field(default=None, max_length=64)
    barcode: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    hsn_sac_code: str | None = Field(default=None, max_length=16)
    salt_composition: str | None = Field(default=None, max_length=240)
    drug_schedule: str | None = Field(default=None, max_length=16)
    kitchen_station: str | None = Field(default=None, max_length=32)
    base_unit_id: UUID
    sale_unit_id: UUID
    purchase_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    mrp: Decimal | None = Field(default=None, ge=Decimal("0"))
    selling_price: Decimal = Field(ge=Decimal("0"))
    wholesale_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    tax_slab_id: UUID
    tax_inclusive: bool = True
    track_inventory: bool = True
    has_batches: bool = False
    is_composite_recipe: bool = False
    low_stock_threshold: Decimal = Field(default=Decimal("5.000"), ge=Decimal("0"))
    image_url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _clean_fields(self) -> "ProductCreate":
        self.name = self.name.strip()
        self.sku = self.sku.strip().upper() if self.sku and self.sku.strip() else None
        self.barcode = self.barcode.strip() if self.barcode and self.barcode.strip() else None
        self.hsn_sac_code = (
            self.hsn_sac_code.strip() if self.hsn_sac_code and self.hsn_sac_code.strip() else None
        )
        self.salt_composition = (
            self.salt_composition.strip()
            if self.salt_composition and self.salt_composition.strip()
            else None
        )
        self.drug_schedule = (
            self.drug_schedule.strip().upper()
            if self.drug_schedule and self.drug_schedule.strip()
            else None
        )
        self.kitchen_station = (
            self.kitchen_station.strip().lower()
            if self.kitchen_station and self.kitchen_station.strip()
            else None
        )
        self.image_url = (
            self.image_url.strip() if self.image_url and self.image_url.strip() else None
        )
        if self.image_url and not (
            self.image_url.startswith("http://")
            or self.image_url.startswith("https://")
            or self.image_url.startswith("/")
        ):
            raise ValueError("image_url must start with http://, https://, or /")
        return self


class ProductUpdate(BaseModel):
    category_id: UUID | None = None
    sku: str | None = Field(default=None, max_length=64)
    barcode: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    hsn_sac_code: str | None = Field(default=None, max_length=16)
    salt_composition: str | None = Field(default=None, max_length=240)
    drug_schedule: str | None = Field(default=None, max_length=16)
    kitchen_station: str | None = Field(default=None, max_length=32)
    base_unit_id: UUID | None = None
    sale_unit_id: UUID | None = None
    purchase_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    mrp: Decimal | None = Field(default=None, ge=Decimal("0"))
    selling_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    wholesale_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    tax_slab_id: UUID | None = None
    tax_inclusive: bool | None = None
    track_inventory: bool | None = None
    has_batches: bool | None = None
    is_composite_recipe: bool | None = None
    low_stock_threshold: Decimal | None = Field(default=None, ge=Decimal("0"))
    image_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class ProductOut(BaseModel):
    id: UUID
    category_id: UUID | None
    category_name: str | None
    sku: str | None
    barcode: str | None
    name: str
    hsn_sac_code: str | None
    salt_composition: str | None
    drug_schedule: str | None
    kitchen_station: str | None = None
    base_unit_id: UUID
    base_unit_code: str
    sale_unit_id: UUID
    sale_unit_code: str
    purchase_price: Decimal
    mrp: Decimal | None
    selling_price: Decimal
    wholesale_price: Decimal | None
    tax_slab_id: UUID
    tax_slab_name: str
    tax_rate_percent: Decimal
    tax_inclusive: bool
    track_inventory: bool
    has_batches: bool
    is_composite_recipe: bool
    low_stock_threshold: Decimal
    image_url: str | None
    is_active: bool
    updated_at: datetime
    recipe: RecipeOut | None = None


class CsvImportErrorRow(BaseModel):
    row: int
    sku: str | None = None
    name: str | None = None
    error: str


class CsvImportRequest(BaseModel):
    csv_text: str = Field(min_length=1)


class CsvImportResponse(BaseModel):
    total_rows: int
    imported_count: int
    skipped_count: int
    errors: list[CsvImportErrorRow]


class DemoSeedRequest(BaseModel):
    preset: str | None = Field(default=None, pattern="^(kirana|restaurant|medical)$")


class DemoSeedResponse(BaseModel):
    preset: str
    categories_created: int
    products_created: int
    conversions_created: int
    recipes_created: int


class ApplyGstRateChangeRequest(BaseModel):
    hsn_sac_code: str = Field(min_length=2, max_length=16)
    target_tax_slab_id: UUID


class ApplyGstRateChangeResponse(BaseModel):
    hsn_sac_code: str
    updated_products_count: int
    target_tax_slab_name: str
    target_rate_percent: Decimal
