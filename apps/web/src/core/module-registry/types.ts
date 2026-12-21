import { ComponentType } from "react";

import { ActiveStoreDetailsResponse, ModuleFlags } from "@/core/auth/client";

export type SlotName =
  | "header_badges"
  | "cart_header"
  | "cart_line_extra"
  | "checkout_options";

export interface SlotProps {
  store: ActiveStoreDetailsResponse;
  extra?: Record<string, string | boolean | undefined>;
}

export interface NavLinkSpec {
  href: string;
  label: string;
  priority: number;
}

export interface ModuleRegistration {
  moduleId: keyof ModuleFlags;
  label: string;
  slots?: Partial<Record<SlotName, ComponentType<SlotProps>>>;
  navLinks?: NavLinkSpec[];
}

export interface LayoutProps {
  store: ActiveStoreDetailsResponse;
}
