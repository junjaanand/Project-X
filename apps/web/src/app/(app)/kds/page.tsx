"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { KdsBoard } from "@/modules/table-kot/kds-board";

export default function KdsPage() {
  return (
    <StoreConfigProvider>
      <KdsBoard />
    </StoreConfigProvider>
  );
}
