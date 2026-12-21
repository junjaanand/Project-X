"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { PosWorkspaceShell } from "@/modules/shell/pos-workspace-shell";

export default function PosPage() {
  return (
    <StoreConfigProvider>
      <PosWorkspaceShell />
    </StoreConfigProvider>
  );
}
