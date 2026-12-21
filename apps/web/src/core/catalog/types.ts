export interface UnitOut {
  id: string;
  code: string;
  name: string;
  allow_decimal: boolean;
}

export interface TaxSlabOut {
  id: string;
  name: string;
  rate_percent: string;
  is_active: boolean;
  effective_from: string;
  effective_to: string | null;
}

export interface HsnLookupOut {
  hsn_code: string;
  description: string;
  rate_percent: string;
  category_hint: string;
  effective_from: string;
  matching_tax_slab_id: string | null;
}

export interface CategoryOut {
  id: string;
  name: string;
  sort_order: number;
}

export interface UnitConversionOut {
  id: string;
  product_id: string | null;
  from_unit_id: string;
  from_unit_code: string;
  to_unit_id: string;
  to_unit_code: string;
  multiplier: string;
}

export interface RecipeItemOut {
  id: string;
  ingredient_product_id: string;
  ingredient_name: string;
  ingredient_base_unit_code: string;
  qty_in_base_unit: string;
}

export interface RecipeOut {
  id: string;
  finished_product_id: string;
  yield_qty_base: string;
  notes: string | null;
  items: RecipeItemOut[];
}

export interface ProductOut {
  id: string;
  category_id: string | null;
  category_name: string | null;
  sku: string | null;
  barcode: string | null;
  name: string;
  hsn_sac_code: string | NoneOrString;
  salt_composition: string | null;
  drug_schedule: string | null;
  kitchen_station?: string | null;
  base_unit_id: string;
  base_unit_code: string;
  sale_unit_id: string;
  sale_unit_code: string;
  purchase_price: string;
  mrp: string | null;
  selling_price: string;
  wholesale_price: string | null;
  tax_slab_id: string;
  tax_slab_name: string;
  tax_rate_percent: string;
  tax_inclusive: boolean;
  track_inventory: boolean;
  has_batches: boolean;
  is_composite_recipe: boolean;
  low_stock_threshold: string;
  image_url: string | null;
  is_active: boolean;
  updated_at: string;
  recipe: RecipeOut | null;
}

type NoneOrString = string | null;

export interface CsvImportErrorRow {
  row: number;
  sku: string | null;
  name: string | null;
  error: string;
}

export interface CsvImportResponse {
  total_rows: number;
  imported_count: number;
  skipped_count: number;
  errors: CsvImportErrorRow[];
}

export interface DemoSeedResponse {
  preset: string;
  categories_created: number;
  products_created: number;
  conversions_created: number;
  recipes_created: number;
}
