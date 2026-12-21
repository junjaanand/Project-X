"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { StaffWorkspace } from "@/modules/staff/staff-workspace";

export default function StaffPage() {
  return (
    <StoreConfigProvider>
      <StaffWorkspace />
    </StoreConfigProvider>
  );
}
