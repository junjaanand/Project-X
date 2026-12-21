export type StorePreset = "kirana" | "restaurant" | "medical";
export type RegistrationType = "regular" | "composition" | "unregistered";
export type LayoutId = "counter_grid" | "table_floor" | "counter_search" | "counter_quick";

export interface ModuleFlags {
  table_kot: boolean;
  recipe_deduction: boolean;
  batch_expiry: boolean;
  unit_splitting: boolean;
  hostel_wallet: boolean;
  udhaar_credit: boolean;
  vision_checkout: boolean;
  supplier_bill_scan: boolean;
  owner_ai_copilot: boolean;
}

export interface StoreConfigPayload {
  store_type: StorePreset;
  layout: LayoutId;
  modules: ModuleFlags;
  billing: {
    gst_enabled: boolean;
    gst_mode: "inclusive" | "exclusive";
    default_state_code: string;
    invoice_prefix: string;
    round_off_enabled: boolean;
    allow_negative_stock?: boolean;
    receipt_format: "thermal_58mm" | "thermal_80mm" | "a4_pdf";
    service_charge_percent: string;
    service_charge_tax_rate_percent?: string;
  };
  ui: {
    language: "en" | "hi" | "mr";
    currency_symbol: string;
    quick_buttons: string[];
    kitchen_stations: string[];
  };
}

export interface StoreMembershipSummary {
  store_id: string;
  store_name: string;
  registration_type: RegistrationType;
  role: string;
  layout?: string | null;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: {
    id: string;
    full_name: string;
    email: string | null;
    phone: string | null;
  };
  active_store_id: string | null;
  active_role: string | null;
  active_device_id: string | null;
  stores: StoreMembershipSummary[];
}

export interface SeededSummary {
  units_count: number;
  tax_slabs_count: number;
  invoice_counters_count: number;
  floor_tables_count: number;
  financial_year: string;
  primary_doc_type: string;
}

export interface OnboardStoreResponse {
  store_id: string;
  store_name: string;
  registration_type: RegistrationType;
  device_id: string;
  device_code: string;
  access_token: string;
  expires_in: number;
  config: StoreConfigPayload;
  seeded: SeededSummary;
}

export interface DemoSuiteStoreSummary {
  store_id: string;
  name: string;
  preset: StorePreset;
  layout: LayoutId;
  invoices_created: number;
  kots_created: number;
  created_fresh: boolean;
}

export interface SeedDemoSuiteResponse {
  active_store_id: string;
  access_token: string;
  expires_in: number;
  stores_seeded: DemoSuiteStoreSummary[];
  all_stores: StoreMembershipSummary[];
}

export interface ActiveStoreDetailsResponse {
  store_id: string;
  name: string;
  legal_name: string | null;
  registration_type: RegistrationType;
  gstin: string | NoneOrString;
  state_code: string;
  upi_vpa: string | NoneOrString;
  role: string;
  device_id: string | null;
  config: StoreConfigPayload;
  seeded: SeededSummary;
}

type NoneOrString = string | null;

export const INDIAN_STATES = [
  { code: "27", label: "27 — Maharashtra" },
  { code: "29", label: "29 — Karnataka" },
  { code: "07", label: "07 — Delhi" },
  { code: "24", label: "24 — Gujarat" },
  { code: "33", label: "33 — Tamil Nadu" },
  { code: "09", label: "09 — Uttar Pradesh" },
  { code: "36", label: "36 — Telangana" },
  { code: "19", label: "19 — West Bengal" },
  { code: "08", label: "08 — Rajasthan" },
  { code: "06", label: "06 — Haryana" },
] as const;

export function defaultModulesForPreset(preset: StorePreset): ModuleFlags {
  if (preset === "restaurant") {
    return {
      table_kot: true,
      recipe_deduction: true,
      batch_expiry: false,
      unit_splitting: false,
      hostel_wallet: false,
      udhaar_credit: true,
      vision_checkout: false,
      supplier_bill_scan: false,
      owner_ai_copilot: false,
    };
  }
  if (preset === "medical") {
    return {
      table_kot: false,
      recipe_deduction: false,
      batch_expiry: true,
      unit_splitting: true,
      hostel_wallet: false,
      udhaar_credit: true,
      vision_checkout: false,
      supplier_bill_scan: false,
      owner_ai_copilot: false,
    };
  }
  return {
    table_kot: false,
    recipe_deduction: false,
    batch_expiry: false,
    unit_splitting: true,
    hostel_wallet: false,
    udhaar_credit: true,
    vision_checkout: false,
    supplier_bill_scan: false,
    owner_ai_copilot: false,
  };
}

let inMemoryAccessToken: string | null = null;
let inflightRefreshPromise: Promise<AuthTokenResponse | null> | null = null;

export function getAccessToken(): string | null {
  if (inMemoryAccessToken) return inMemoryAccessToken;
  if (typeof window !== "undefined") {
    const saved = window.sessionStorage.getItem("px_access_token");
    if (saved) {
      inMemoryAccessToken = saved;
      return saved;
    }
  }
  return null;
}

export function setAccessToken(token: string | null): void {
  const changed = inMemoryAccessToken !== token;
  inMemoryAccessToken = token;
  if (typeof window !== "undefined") {
    if (token) {
      window.sessionStorage.setItem("px_access_token", token);
    } else {
      window.sessionStorage.removeItem("px_access_token");
    }
    if (changed) {
      window.dispatchEvent(new CustomEvent("px-auth-changed", { detail: { token } }));
    }
  }
}

export async function refreshAccessToken(): Promise<AuthTokenResponse | null> {
  if (inflightRefreshPromise) {
    return inflightRefreshPromise;
  }
  inflightRefreshPromise = (async () => {
    try {
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          setAccessToken(null);
        }
        return null;
      }
      const data = (await res.json()) as AuthTokenResponse;
      setAccessToken(data.access_token);
      return data;
    } catch {
      // Preserve offline/cached session state when network is unreachable
      return null;
    } finally {
      inflightRefreshPromise = null;
    }
  })();
  return inflightRefreshPromise;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  let token = getAccessToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let res = await fetch(path, {
    ...init,
    headers,
    credentials: "include",
  });

  if (res.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      token = refreshed.access_token;
      headers.set("Authorization", `Bearer ${token}`);
      res = await fetch(path, {
        ...init,
        headers,
        credentials: "include",
      });
    }
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string | Array<{ msg?: string }> };
      if (typeof errBody.detail === "string") {
        message = errBody.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
        message = errBody.detail[0].msg;
      }
    } catch {
      // ignore non-json errors
    }
    throw new ApiError(res.status, message);
  }

  return (await res.json()) as T;
}

/** Provision the 3-store demo showcase (Kirana, Spice Kitchen, MedPlus) and activate primary token. */
export async function seedDemoStoreSuite(): Promise<SeedDemoSuiteResponse> {
  const res = await apiFetch<SeedDemoSuiteResponse>("/api/v1/stores/seed-demo-suite", {
    method: "POST",
  });
  setAccessToken(res.access_token);
  return res;
}
