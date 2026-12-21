import { ProductOut, UnitConversionOut } from "@/core/catalog/types";
import { parseScaled, roundHalfUpDiv } from "@/core/money/gst";

export interface WeightPill {
  label: string;
  targetCode: string;
  qtySold: string;
  saleUnitId: string;
}

const SCALE_4 = 10000n;

function formatScaled4(scaled: bigint): string {
  const whole = scaled / SCALE_4;
  const frac = (scaled % SCALE_4).toString().padStart(4, "0");
  return `${whole.toString()}.${frac}`;
}

function findConversionMultiplier(
  productId: string,
  fromCode: string,
  toCode: string,
  conversions: UnitConversionOut[]
): { direction: "mul" | "div"; multiplierScaled4: bigint } | null {
  const ordered = [...conversions].sort((a, b) => {
    if (a.product_id === productId && b.product_id !== productId) return -1;
    if (a.product_id !== productId && b.product_id === productId) return 1;
    return 0;
  });

  for (const c of ordered) {
    if (c.product_id !== null && c.product_id !== productId) continue;
    if (c.from_unit_code === fromCode && c.to_unit_code === toCode) {
      return { direction: "mul", multiplierScaled4: parseScaled(c.multiplier, 4) };
    }
    if (c.from_unit_code === toCode && c.to_unit_code === fromCode) {
      return { direction: "div", multiplierScaled4: parseScaled(c.multiplier, 4) };
    }
  }
  return null;
}

function convertQtyUsingConversions(
  productId: string,
  qtyScaled4: bigint,
  fromCode: string,
  saleCode: string,
  conversions: UnitConversionOut[]
): string | null {
  if (fromCode === saleCode) {
    return formatScaled4(qtyScaled4);
  }
  const conv = findConversionMultiplier(productId, fromCode, saleCode, conversions);
  if (!conv || conv.multiplierScaled4 <= 0n) {
    return null;
  }
  if (conv.direction === "mul") {
    const out = roundHalfUpDiv(qtyScaled4 * conv.multiplierScaled4, SCALE_4);
    return out > 0n ? formatScaled4(out) : null;
  }
  const out = roundHalfUpDiv(qtyScaled4 * SCALE_4, conv.multiplierScaled4);
  return out > 0n ? formatScaled4(out) : null;
}

const WEIGHT_PILL_SPECS: Array<{ label: string; unitCode: string; qtyScaled4: bigint }> = [
  { label: "100g", unitCode: "g", qtyScaled4: 1000000n },
  { label: "250g", unitCode: "g", qtyScaled4: 2500000n },
  { label: "500g", unitCode: "g", qtyScaled4: 5000000n },
  { label: "1kg", unitCode: "kg", qtyScaled4: 10000n },
];

const VOLUME_PILL_SPECS: Array<{ label: string; unitCode: string; qtyScaled4: bigint }> = [
  { label: "100ml", unitCode: "ml", qtyScaled4: 1000000n },
  { label: "250ml", unitCode: "ml", qtyScaled4: 2500000n },
  { label: "500ml", unitCode: "ml", qtyScaled4: 5000000n },
  { label: "1L", unitCode: "l", qtyScaled4: 10000n },
];

/**
 * Derive quick loose-weight/volume pills mapped via unit_conversions into product.sale_unit_id.
 */
export function getWeightPillsForProduct(
  product: ProductOut,
  conversions: UnitConversionOut[]
): WeightPill[] {
  const isWeight =
    product.base_unit_code === "g" ||
    product.base_unit_code === "kg" ||
    product.sale_unit_code === "g" ||
    product.sale_unit_code === "kg";
  const isVolume =
    product.base_unit_code === "ml" ||
    product.base_unit_code === "l" ||
    product.sale_unit_code === "ml" ||
    product.sale_unit_code === "l";

  const specs = isWeight ? WEIGHT_PILL_SPECS : isVolume ? VOLUME_PILL_SPECS : [];
  if (specs.length === 0) return [];

  const pills: WeightPill[] = [];
  for (const spec of specs) {
    const converted = convertQtyUsingConversions(
      product.id,
      spec.qtyScaled4,
      spec.unitCode,
      product.sale_unit_code,
      conversions
    );
    if (converted) {
      pills.push({
        label: spec.label,
        targetCode: spec.unitCode,
        qtySold: converted,
        saleUnitId: product.sale_unit_id,
      });
    }
  }
  return pills;
}
