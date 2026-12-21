"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { DashboardWorkspace } from "@/modules/reports/dashboard-workspace";

export default function DashboardPage() {
  return (
    <StoreConfigProvider>
      <DashboardWorkspace />
    </StoreConfigProvider>
  );
}
