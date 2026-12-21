"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { ReturnsWorkspace } from "@/modules/returns/returns-workspace";

export default function ReturnsPage() {
  return (
    <StoreConfigProvider>
      <ReturnsWorkspace />
    </StoreConfigProvider>
  );
}
