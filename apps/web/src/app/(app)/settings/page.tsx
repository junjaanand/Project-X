"use client";

import { StoreConfigProvider } from "@/core/store-config/context";
import { SettingsWorkspace } from "@/modules/settings/settings-workspace";

export default function SettingsPage() {
  return (
    <StoreConfigProvider>
      <SettingsWorkspace />
    </StoreConfigProvider>
  );
}
