export interface ApiHealthResponse {
  status: "ok" | "degraded";
  service: string;
  db: "ok" | "unconfigured" | "unreachable";
  db_role?: string | null;
  rls_enforced: boolean;
  error?: string;
}

export function formatDbStatusLabel(health: ApiHealthResponse | null): string {
  if (!health) return "Checking API...";
  if (health.db === "ok" && health.rls_enforced) {
    return `Connected (${health.db_role ?? "app_user"}, RLS enforced)`;
  }
  if (health.db === "ok") {
    return `Connected (${health.db_role ?? "unknown"}, RLS NOT enforced)`;
  }
  if (health.db === "unconfigured") {
    return "API live — Postgres URL not configured yet in apps/api/.env";
  }
  return `Database unreachable (${health.error ?? "error"})`;
}
