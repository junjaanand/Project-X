"use client";

import { UserPlus, X } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/core/auth/client";
import { CustomerOut } from "@/core/parties/types";

export function CustomerPicker({
  customers,
  selectedCustomerId,
  onSelectCustomer,
  onCustomerCreated,
  compact = false,
  label = "Customer Account (Udhaar / Khata)",
}: {
  customers: CustomerOut[];
  selectedCustomerId: string | null;
  onSelectCustomer: (customer: CustomerOut | null) => void;
  onCustomerCreated: (customer: CustomerOut) => void;
  compact?: boolean;
  label?: string;
}) {
  const [search, setSearch] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [newName, setNewName] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [newLimit, setNewLimit] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const selected = useMemo(
    () => customers.find((c) => c.id === selectedCustomerId) ?? null,
    [customers, selectedCustomerId]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return customers.slice(0, 20);
    return customers
      .filter(
        (c) =>
          c.name.toLowerCase().includes(q) ||
          (c.phone?.toLowerCase().includes(q) ?? false) ||
          (c.roll_number?.toLowerCase().includes(q) ?? false) ||
          (c.room_number?.toLowerCase().includes(q) ?? false)
      )
      .slice(0, 20);
  }, [customers, search]);

  async function handleQuickCreate() {
    if (!newName.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      const created = await apiFetch<CustomerOut>("/api/v1/customers", {
        method: "POST",
        body: JSON.stringify({
          name: newName.trim(),
          phone: newPhone.trim() || null,
          credit_limit: newLimit.trim() || null,
        }),
      });
      onCustomerCreated(created);
      onSelectCustomer(created);
      setNewName("");
      setNewPhone("");
      setNewLimit("");
      setShowAdd(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create customer.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-2 rounded-md border bg-muted/20 p-2.5 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium text-foreground">{label}</span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 px-2 text-[11px]"
          onClick={() => setShowAdd((v) => !v)}
        >
          <UserPlus className="mr-1 h-3 w-3" />
          {showAdd ? "Cancel" : "+ New Customer"}
        </Button>
      </div>

      {selected ? (
        <div
          data-testid="selected-customer-pill"
          className="flex items-center justify-between gap-2 rounded border bg-background px-2.5 py-1.5"
        >
          <div className="min-w-0">
            <div className="truncate font-medium">
              {selected.name} {selected.phone ? `(${selected.phone})` : ""}
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
              <span>Udhaar Due: ₹{selected.balance_due}</span>
              {selected.credit_limit ? (
                <Badge variant="outline" className="h-4 px-1 text-[10px]">
                  Limit ₹{selected.credit_limit}
                </Badge>
              ) : null}
            </div>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-6 w-6 p-0"
            aria-label="Clear selected customer"
            onClick={() => onSelectCustomer(null)}
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
      ) : (
        <div className="space-y-1.5">
          {!compact ? (
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search saved customer by name / phone..."
              className="h-8 text-xs"
            />
          ) : null}
          <select
            aria-label="Select customer account"
            value={selectedCustomerId ?? ""}
            onChange={(e) => {
              const found = customers.find((c) => c.id === e.target.value) ?? null;
              onSelectCustomer(found);
            }}
            className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
          >
            <option value="">Walk-in / Select customer...</option>
            {filtered.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
                {c.phone ? ` · ${c.phone}` : ""}
                {Number(c.balance_due) > 0 ? ` (Due ₹${c.balance_due})` : ""}
              </option>
            ))}
          </select>
        </div>
      )}

      {showAdd ? (
        <div className="space-y-1.5 rounded border bg-background p-2">
          <div className="grid grid-cols-2 gap-1.5">
            <Input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Customer name *"
              className="h-7 text-xs"
            />
            <Input
              value={newPhone}
              onChange={(e) => setNewPhone(e.target.value)}
              placeholder="Phone (WhatsApp)"
              className="h-7 text-xs"
            />
          </div>
          <div className="flex items-center gap-1.5">
            <Input
              type="text"
              inputMode="decimal"
              value={newLimit}
              onChange={(e) => setNewLimit(e.target.value)}
              placeholder="Credit limit ₹ (optional)"
              className="h-7 flex-1 text-xs"
            />
            <Button
              type="button"
              size="sm"
              className="h-7 px-2.5 text-xs"
              disabled={creating || !newName.trim()}
              onClick={() => void handleQuickCreate()}
            >
              {creating ? "Saving..." : "Save Customer"}
            </Button>
          </div>
          {createError ? <p className="text-[11px] text-destructive">{createError}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
