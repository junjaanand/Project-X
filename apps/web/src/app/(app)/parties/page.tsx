"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { PartiesWorkspace } from "@/modules/parties/parties-workspace";

export default function PartiesPage() {
  return (
    <StoreConfigProvider>
      <PartiesWorkspace />
    </StoreConfigProvider>
  );
}
