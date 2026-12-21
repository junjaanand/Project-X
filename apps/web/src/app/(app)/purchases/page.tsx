"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { PurchasesWorkspace } from "@/modules/purchases/purchases-workspace";

export default function PurchasesPage() {
  return (
    <StoreConfigProvider>
      <PurchasesWorkspace />
    </StoreConfigProvider>
  );
}
