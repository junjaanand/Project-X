/**
 * Clean English string catalog ready for future Hindi/Marathi localization.
 * Dynamic domain data stays English/catalog-driven; UI chrome resolves through `t(key)`.
 */

export const EN_MESSAGES = {
  // Navigation
  "nav.posCounter": "POS Counter",
  "nav.catalog": "Catalog",
  "nav.kds": "Kitchen KDS",
  "nav.purchases": "Purchases & Stock",
  "nav.returns": "Returns & Bills",
  "nav.parties": "Parties & Udhaar",
  "nav.dashboard": "Dashboard",
  "nav.staff": "Staff & Audit",
  "nav.settings": "Settings",
  "nav.workspace": "Workspace",
  "nav.switchStaffPin": "Switch Staff (PIN)",
  "nav.signOut": "Sign Out",

  // Shared states
  "state.loading": "Loading store workspace...",
  "state.retry": "Retry",
  "state.refresh": "Refresh",
  "state.empty": "Nothing recorded yet.",
  "state.backToPos": "Back to POS Counter",

  // Quick-PIN modal
  "pin.title": "Counter Quick-PIN Switch",
  "pin.subtitle": "Choose a staff member on this terminal and enter their 4-digit PIN.",
  "pin.noDeviceWarning": "No active counter device bound to this browser session. Re-login to bind a device before switching.",
  "pin.noStaff": "No staff members with a PIN found. Set a 4-digit PIN in Staff & Audit first.",
  "pin.lockedBadge": "PIN Locked",
  "pin.noPinBadge": "No PIN",
  "pin.clear": "Clear",
  "pin.backspace": "Del",
  "pin.submit": "Unlock & Switch",
  "pin.switching": "Verifying PIN...",
  "pin.cancel": "Cancel",

  // Owner Dashboard
  "dash.title": "Owner Business Dashboard",
  "dash.subtitle": "Exact sales, returns, stock-ledger COGS profit, top SKUs, and payment split.",
  "dash.loading": "Computing store analytics...",
  "dash.restrictedTitle": "Restricted Access",
  "dash.restrictedDesc": "Dashboard analytics are available to Owner and Manager roles only.",
  "dash.managerMaskNotice": "Manager View: Cost prices, COGS, and Gross Profit are hidden per store RBAC policy.",
  "dash.grossSales": "Today's Gross Sales",
  "dash.returns": "Credit Notes / Returns",
  "dash.netSales": "Net Sales",
  "dash.grossProfit": "Gross Profit",
  "dash.cogs": "COGS (Ledger)",
  "dash.udhaarCollected": "Udhaar Collected Today",
  "dash.purchasesToday": "Purchases Recorded",
  "dash.paymentSplit": "Payment Mode Split",
  "dash.topSkus": "Top Selling SKUs",
  "dash.lowStock": "Low-Stock Alerts",
  "dash.noSalesYet": "No issued invoices on this business date yet.",
  "dash.noLowStock": "All tracked inventory items are above low-stock thresholds.",
  "dash.restockAction": "Restock via Purchases",

  // Staff & Audit
  "staff.title": "Staff Access, Quick-PIN & Audit Log",
  "staff.subtitle": "Manage roles, 4-digit terminal PINs, account lockouts, and immutable activity logs.",
  "staff.addTitle": "Add Staff Member",
  "staff.listTitle": "Active & Inactive Staff",
  "staff.auditTitle": "Store Audit Trail",
  "staff.emptyAudit": "No audit entries match this filter.",
  "staff.setPin": "Set PIN",
  "staff.unlockPin": "Unlock PIN",
  "staff.switchNow": "Quick Switch",

  // Settings
  "settings.title": "Store Configuration & Module Engine",
  "settings.subtitle": "Swap counter/table layouts, toggle feature modules, billing GST rules, and UI language.",
  "settings.save": "Save Store Config",
  "settings.saving": "Saving Configuration...",
  "settings.savedNotice": "Store configuration saved and activated across terminal workspaces.",
  "settings.conflictWarning": "Dependency rule check:",
} as const;

export type MessageKey = keyof typeof EN_MESSAGES;

export function t(key: MessageKey): string {
  return EN_MESSAGES[key];
}
