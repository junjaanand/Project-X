import { ApiOrderOut } from "@/core/pos/cart";

export type FloorTableStatus = "available" | "occupied" | "kot_active" | "bill_printed";
export type KotStatus = "queued" | "preparing" | "ready" | "served" | "cancelled";

export interface FloorTableOut {
  id: string;
  zone_name: string;
  table_number: string;
  capacity: number;
  status: FloorTableStatus;
  active_order_id: string | null;
  active_order_status: string | null;
  active_order_version: number | null;
  active_order_grand_total: string | null;
  kot_rounds_count: number;
  active_kots_count: number;
  pending_lines_count: number;
  created_at: string;
}

export interface KotItemOut {
  id: string;
  kot_id: string;
  order_line_id: string;
  product_id: string;
  product_name: string;
  qty_sold: string;
  unit_code: string;
  station: string;
  notes: string | null;
  status: KotStatus;
  created_at: string;
}

export interface KotOut {
  id: string;
  order_id: string;
  table_id: string | null;
  table_number: string | null;
  kot_number: string;
  round_number: number;
  station: string;
  status: KotStatus;
  notes: string | null;
  started_at: string | null;
  ready_at: string | null;
  served_at: string | null;
  printed_at: string | null;
  created_at: string;
  updated_at: string;
  items: KotItemOut[];
}

export interface SendKotResponse {
  order: ApiOrderOut;
  kots: KotOut[];
  round_number: number;
  recipe_consumption_preview: Array<{
    ingredient_product_id: string;
    ingredient_name: string;
    qty_consumed_base: string;
  }>;
}

export interface StoreWsMessage {
  event_id?: string;
  event_type: string;
  store_id: string;
  payload?: Record<string, unknown>;
  created_at?: string;
  role?: string;
  station?: string | null;
}
