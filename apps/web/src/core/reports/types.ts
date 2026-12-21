import { StoreConfigPayload } from "@/core/auth/client";

export type StaffRole =
  | "owner"
  | "manager"
  | "cashier"
  | "captain"
  | "kitchen_chef"
  | "inventory_clerk";

export const STAFF_ROLES: { value: StaffRole; label: string }[] = [
  { value: "owner", label: "Owner" },
  { value: "manager", label: "Manager" },
  { value: "cashier", label: "Cashier" },
  { value: "captain", label: "Captain" },
  { value: "kitchen_chef", label: "Kitchen Chef" },
  { value: "inventory_clerk", label: "Inventory Clerk" },
];

export interface TopSkuStat {
  product_id: string;
  product_name: string;
  unit_code: string;
  qty_sold: string;
  revenue: string;
  invoice_count: number;
}

export interface PaymentSplitItem {
  method: string;
  amount: string;
  count: number;
  share_percent: string;
}

export interface LowStockDashboardItem {
  product_id: string;
  sku: string | null;
  product_name: string;
  base_unit_code: string;
  qty_on_hand_base: string;
  low_stock_threshold: string;
  avg_cost: string | null;
}

export interface ExpiringBatchDashboardItem {
  batch_id: string;
  product_id: string;
  sku: string | null;
  product_name: string;
  batch_number: string;
  expiry_date: string;
  days_to_expiry: number;
  qty_remaining_base: string;
  base_unit_code: string;
  is_expired: boolean;
}

export interface DashboardReportResponse {
  business_date: string;
  viewer_role: string;
  cost_hidden: boolean;
  gross_sales: string;
  taxable_revenue: string;
  tax_collected: string;
  returns_total: string;
  net_sales: string;
  invoice_count: number;
  credit_note_count: number;
  voided_count: number;
  udhaar_collected_today: string;
  cogs: string | null;
  gross_profit: string | null;
  gross_margin_percent: string | null;
  purchases_today: string | null;
  top_skus: TopSkuStat[];
  payment_split: PaymentSplitItem[];
  low_stock_count: number;
  low_stock_items: LowStockDashboardItem[];
  expiring_soon_count: number;
  expiring_soon_batches: ExpiringBatchDashboardItem[];
}

export interface StaffMemberResponse {
  membership_id: string;
  user_id: string;
  full_name: string;
  email: string | null;
  phone: string | null;
  role: StaffRole;
  has_pin: boolean;
  is_locked: boolean;
  is_active: boolean;
}

export interface PinStaffOption {
  membership_id: string;
  user_id: string;
  full_name: string;
  role: StaffRole;
  has_pin: boolean;
  is_locked: boolean;
}

export interface PinContextResponse {
  current_user_id: string;
  current_user_name: string;
  current_role: StaffRole;
  device_id: string | null;
  staff: PinStaffOption[];
}

export interface AuditLogEntryOut {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  actor_user_id: string | null;
  actor_name: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ModuleRuleOut {
  id: keyof StoreConfigPayload["modules"];
  label: string;
  description: string;
  category: string;
  requires_modules: Array<keyof StoreConfigPayload["modules"]>;
  conflicts_modules: Array<keyof StoreConfigPayload["modules"]>;
  requires_layouts: Array<StoreConfigPayload["layout"]>;
  recommended_presets: string[];
}
