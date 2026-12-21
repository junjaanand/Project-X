"use client";

import {
  CheckCircle2,
  ClipboardList,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  Unlock,
  UserPlus,
  Users,
} from "lucide-react";
import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { AppNavHeader } from "@/components/app-nav-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/core/auth/client";
import { t } from "@/core/i18n/messages";
import {
  AuditLogEntryOut,
  STAFF_ROLES,
  StaffMemberResponse,
  StaffRole,
} from "@/core/reports/types";
import { useStoreConfig } from "@/core/store-config/context";
import { PinSwitchModal } from "@/modules/staff/pin-switch-modal";

interface StaffBundle {
  staff: StaffMemberResponse[];
  logs: AuditLogEntryOut[];
}

async function fetchStaffBundle(actionFilter: string, entityFilter: string): Promise<StaffBundle> {
  const params = new URLSearchParams({ limit: "60" });
  if (actionFilter.trim()) params.set("action", actionFilter.trim());
  if (entityFilter !== "all") params.set("entity_type", entityFilter);

  const [staff, logs] = await Promise.all([
    apiFetch<StaffMemberResponse[]>("/api/v1/stores/staff"),
    apiFetch<AuditLogEntryOut[]>(`/api/v1/stores/audit-logs?${params.toString()}`),
  ]);
  return { staff, logs };
}

export function StaffWorkspace() {
  const { store, loading, error, refreshStore } = useStoreConfig();

  const [bundle, setBundle] = useState<StaffBundle | null>(null);
  const [loadingData, setLoadingData] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Add staff form (owner only)
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<StaffRole>("cashier");
  const [initialPin, setInitialPin] = useState("");
  const [creating, setCreating] = useState(false);

  // Per-member inline PIN reset state
  const [pinDrafts, setPinDrafts] = useState<Record<string, string>>({});
  const [savingMemberId, setSavingMemberId] = useState<string | null>(null);

  // Audit filters
  const [actionFilter, setActionFilter] = useState("");
  const [entityFilter, setEntityFilter] = useState("all");

  // Quick-PIN Modal
  const [pinModalOpen, setPinModalOpen] = useState(false);

  const canManage = store?.role === "owner" || store?.role === "manager";
  const isOwner = store?.role === "owner";
  const storeId = store?.store_id ?? "";
  const storeRole = store?.role ?? "";

  useEffect(() => {
    if (!storeId || !canManage) return;
    let active = true;
    void fetchStaffBundle(actionFilter, entityFilter)
      .then((res) => {
        if (!active) return;
        setBundle(res);
        setActionError(null);
      })
      .catch((err) => {
        if (!active) return;
        setActionError(err instanceof Error ? err.message : "Failed to load staff roster.");
      })
      .finally(() => {
        if (!active) return;
        setLoadingData(false);
        setFetching(false);
      });
    return () => {
      active = false;
    };
  }, [storeId, storeRole, canManage, actionFilter, entityFilter]);

  async function reloadNow() {
    if (!canManage) return;
    setFetching(true);
    try {
      const next = await fetchStaffBundle(actionFilter, entityFilter);
      setBundle(next);
      setActionError(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to refresh staff data.");
    } finally {
      setFetching(false);
      setLoadingData(false);
    }
  }

  async function handleAddStaff(e: FormEvent) {
    e.preventDefault();
    if (!isOwner) return;
    setActionError(null);
    setNotice(null);
    if (initialPin && !/^\d{4}$/.test(initialPin)) {
      setActionError("PIN must be exactly 4 digits.");
      return;
    }
    setCreating(true);
    try {
      const created = await apiFetch<StaffMemberResponse>("/api/v1/stores/staff", {
        method: "POST",
        body: JSON.stringify({
          full_name: fullName,
          email: email.trim() || null,
          phone: phone.trim() || null,
          password,
          role,
          pin: initialPin.trim() || null,
        }),
      });
      setFullName("");
      setEmail("");
      setPhone("");
      setPassword("");
      setInitialPin("");
      setNotice(`Added ${created.full_name} (${created.role}).`);
      await reloadNow();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to add staff member.");
    } finally {
      setCreating(false);
    }
  }

  async function handleUpdateRole(member: StaffMemberResponse, nextRole: StaffRole) {
    if (!isOwner || nextRole === member.role) return;
    setSavingMemberId(member.membership_id);
    setActionError(null);
    setNotice(null);
    try {
      await apiFetch<StaffMemberResponse>(`/api/v1/stores/staff/${member.membership_id}`, {
        method: "PATCH",
        body: JSON.stringify({ role: nextRole }),
      });
      setNotice(`Updated ${member.full_name} to role ${nextRole}.`);
      await reloadNow();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Role update failed.");
    } finally {
      setSavingMemberId(null);
    }
  }

  async function handleToggleActive(member: StaffMemberResponse) {
    if (!isOwner) return;
    setSavingMemberId(member.membership_id);
    setActionError(null);
    setNotice(null);
    try {
      await apiFetch<StaffMemberResponse>(`/api/v1/stores/staff/${member.membership_id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !member.is_active }),
      });
      setNotice(
        `${member.full_name} ${!member.is_active ? "activated" : "deactivated"}.`
      );
      await reloadNow();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Status update failed.");
    } finally {
      setSavingMemberId(null);
    }
  }

  async function handleSetPin(member: StaffMemberResponse) {
    const pin = (pinDrafts[member.membership_id] ?? "").trim();
    if (!/^\d{4}$/.test(pin)) {
      setActionError("Enter a 4-digit PIN (e.g. 1234).");
      return;
    }
    setSavingMemberId(member.membership_id);
    setActionError(null);
    setNotice(null);
    try {
      if (isOwner) {
        await apiFetch<StaffMemberResponse>(`/api/v1/stores/staff/${member.membership_id}`, {
          method: "PATCH",
          body: JSON.stringify({ pin }),
        });
      } else {
        await apiFetch<{ status: string }>("/api/v1/auth/staff-pin", {
          method: "POST",
          body: JSON.stringify({ membership_id: member.membership_id, pin }),
        });
      }
      setPinDrafts((prev) => ({ ...prev, [member.membership_id]: "" }));
      setNotice(`4-digit PIN saved for ${member.full_name}.`);
      await reloadNow();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to save PIN.");
    } finally {
      setSavingMemberId(null);
    }
  }

  async function handleUnlockPin(member: StaffMemberResponse) {
    if (!isOwner) return;
    setSavingMemberId(member.membership_id);
    setActionError(null);
    setNotice(null);
    try {
      await apiFetch<StaffMemberResponse>(`/api/v1/stores/staff/${member.membership_id}`, {
        method: "PATCH",
        body: JSON.stringify({ unlock_pin: true }),
      });
      setNotice(`PIN lock cleared for ${member.full_name}.`);
      await reloadNow();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to unlock PIN.");
    } finally {
      setSavingMemberId(null);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("staff.title")} subtitle={t("staff.subtitle")} />
        <main className="mx-auto max-w-7xl p-6 text-sm text-muted-foreground">
          {t("state.loading")}
        </main>
      </div>
    );
  }

  if (error || !store) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("staff.title")} subtitle={t("staff.subtitle")} />
        <main className="mx-auto max-w-4xl p-6">
          <Card>
            <CardContent className="flex items-center justify-between py-6">
              <span>{error ?? "Unable to load store context."}</span>
              <Button onClick={() => void refreshStore()}>{t("state.retry")}</Button>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  if (!canManage) {
    return (
      <div className="min-h-screen bg-background">
        <AppNavHeader title={t("staff.title")} subtitle={t("staff.subtitle")} />
        <main className="mx-auto max-w-3xl p-6">
          <Card data-testid="staff-restricted-card">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-amber-800">
                <ShieldAlert className="h-5 w-5" />
                Staff Console Restricted
              </CardTitle>
              <CardDescription>
                Active role is <strong>{store.role}</strong>. Use Quick-PIN Switch to hand control
                back to an Owner or Manager.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-2">
              <Button nativeButton={false} variant="outline" render={<Link href="/pos" />}>
                {t("state.backToPos")}
              </Button>
              <Button
                data-testid="restricted-open-pin-btn"
                onClick={() => setPinModalOpen(true)}
              >
                <KeyRound className="mr-1.5 h-4 w-4" />
                {t("nav.switchStaffPin")}
              </Button>
            </CardContent>
          </Card>
          <PinSwitchModal
            open={pinModalOpen}
            onClose={() => setPinModalOpen(false)}
            onSwitched={() => void reloadNow()}
          />
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <AppNavHeader title={t("staff.title")} subtitle={t("staff.subtitle")} />

      <main className="mx-auto max-w-7xl space-y-6 p-4 md:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-4">
          <div className="flex items-center gap-2 text-sm">
            <Users className="h-4 w-4 text-emerald-700" />
            <span>
              Signed in with role{" "}
              <Badge variant="secondary" className="ml-1 uppercase">
                {store.role}
              </Badge>
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="default"
              size="sm"
              data-testid="staff-page-pin-switch-btn"
              onClick={() => setPinModalOpen(true)}
            >
              <KeyRound className="mr-1.5 h-3.5 w-3.5" />
              {t("nav.switchStaffPin")}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={fetching}
              onClick={() => void reloadNow()}
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${fetching ? "animate-spin" : ""}`} />
              {t("state.refresh")}
            </Button>
          </div>
        </div>

        {notice && (
          <div
            data-testid="staff-notice"
            className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{notice}</span>
          </div>
        )}

        {actionError && (
          <div
            role="alert"
            data-testid="staff-error"
            className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive"
          >
            {actionError}
          </div>
        )}

        {isOwner && (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <UserPlus className="h-4 w-4 text-emerald-700" />
                {t("staff.addTitle")}
              </CardTitle>
              <CardDescription>
                Create staff credentials with an optional 4-digit counter quick-PIN.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form
                onSubmit={(e) => void handleAddStaff(e)}
                className="grid grid-cols-1 gap-3 md:grid-cols-3 lg:grid-cols-6"
              >
                <div className="space-y-1">
                  <Label htmlFor="staff-name">Full Name</Label>
                  <Input
                    id="staff-name"
                    required
                    placeholder="e.g. Raju Patil"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="staff-email">Email (or Phone)</Label>
                  <Input
                    id="staff-email"
                    type="email"
                    placeholder="raju@store.in"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="staff-phone">Phone</Label>
                  <Input
                    id="staff-phone"
                    placeholder="98xxxxxxxx"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="staff-password">Password</Label>
                  <Input
                    id="staff-password"
                    type="password"
                    required
                    minLength={8}
                    placeholder="Min 8 chars"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="staff-role">Role</Label>
                  <select
                    id="staff-role"
                    className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                    value={role}
                    onChange={(e) => setRole(e.target.value as StaffRole)}
                  >
                    {STAFF_ROLES.map((r) => (
                      <option key={r.value} value={r.value}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="staff-pin">4-Digit PIN</Label>
                  <div className="flex gap-2">
                    <Input
                      id="staff-pin"
                      inputMode="numeric"
                      maxLength={4}
                      placeholder="1234"
                      value={initialPin}
                      onChange={(e) => setInitialPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
                    />
                    <Button type="submit" disabled={creating} data-testid="add-staff-btn">
                      <Plus className="mr-1 h-4 w-4" />
                      {creating ? "Adding..." : "Add"}
                    </Button>
                  </div>
                </div>
              </form>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("staff.listTitle")}</CardTitle>
            <CardDescription>
              Set 4-digit terminal PINs, adjust RBAC roles, or clear brute-force lockouts.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loadingData && !bundle ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                Loading staff roster...
              </p>
            ) : !bundle || bundle.staff.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No staff members found.
              </p>
            ) : (
              <div className="space-y-3">
                {bundle.staff.map((member) => {
                  const busy = savingMemberId === member.membership_id;
                  return (
                    <div
                      key={member.membership_id}
                      data-testid={`staff-row-${member.role}`}
                      className="flex flex-col gap-3 rounded-lg border p-3.5 lg:flex-row lg:items-center lg:justify-between"
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold">{member.full_name}</span>
                          <Badge variant="outline" className="capitalize">
                            {member.role.replace("_", " ")}
                          </Badge>
                          {!member.is_active && <Badge variant="destructive">Inactive</Badge>}
                          {member.is_locked ? (
                            <Badge variant="destructive" className="gap-1">
                              <Lock className="h-3 w-3" />
                              PIN Locked
                            </Badge>
                          ) : member.has_pin ? (
                            <Badge variant="secondary">PIN Configured</Badge>
                          ) : (
                            <Badge variant="outline">No PIN</Badge>
                          )}
                        </div>
                        <div className="text-xs text-muted-foreground">
                          {[member.email, member.phone].filter(Boolean).join(" · ") || "No contact"}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {isOwner && (
                          <>
                            <select
                              aria-label={`Role for ${member.full_name}`}
                              disabled={busy}
                              value={member.role}
                              onChange={(e) =>
                                void handleUpdateRole(member, e.target.value as StaffRole)
                              }
                              className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                            >
                              {STAFF_ROLES.map((r) => (
                                <option key={r.value} value={r.value}>
                                  {r.label}
                                </option>
                              ))}
                            </select>

                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={busy}
                              onClick={() => void handleToggleActive(member)}
                            >
                              {member.is_active ? "Deactivate" : "Activate"}
                            </Button>
                          </>
                        )}

                        {member.is_locked && isOwner && (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={busy}
                            onClick={() => void handleUnlockPin(member)}
                          >
                            <Unlock className="mr-1 h-3.5 w-3.5" />
                            {t("staff.unlockPin")}
                          </Button>
                        )}

                        {(isOwner || member.role !== "owner") && (
                          <div className="flex items-center gap-1.5">
                            <Input
                              aria-label={`New PIN for ${member.full_name}`}
                              inputMode="numeric"
                              maxLength={4}
                              placeholder="4-digit PIN"
                              className="h-8 w-28 text-xs"
                              value={pinDrafts[member.membership_id] ?? ""}
                              onChange={(e) =>
                                setPinDrafts((prev) => ({
                                  ...prev,
                                  [member.membership_id]: e.target.value
                                    .replace(/\D/g, "")
                                    .slice(0, 4),
                                }))
                              }
                            />
                            <Button
                              type="button"
                              size="sm"
                              variant="secondary"
                              disabled={busy}
                              data-testid={`set-pin-btn-${member.role}`}
                              onClick={() => void handleSetPin(member)}
                            >
                              {t("staff.setPin")}
                            </Button>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>

        <Card data-testid="audit-log-section">
          <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <ClipboardList className="h-4 w-4 text-emerald-700" />
                {t("staff.auditTitle")}
              </CardTitle>
              <CardDescription>
                Append-only record of config changes, PIN switches, lockouts, and invoices
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                aria-label="Filter audit action"
                placeholder="Filter action (e.g. auth.pin)"
                className="h-8 w-48 text-xs"
                value={actionFilter}
                onChange={(e) => setActionFilter(e.target.value)}
              />
              <select
                aria-label="Filter entity type"
                className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                value={entityFilter}
                onChange={(e) => setEntityFilter(e.target.value)}
              >
                <option value="all">All entities</option>
                <option value="store_membership">Staff & PINs</option>
                <option value="store_config">Store Settings</option>
                <option value="invoice">Invoices</option>
                <option value="purchase">Purchases</option>
                <option value="credit_note">Credit Notes</option>
              </select>
            </div>
          </CardHeader>
          <CardContent>
            {!bundle || bundle.logs.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                {t("staff.emptyAudit")}
              </p>
            ) : (
              <div className="max-h-96 overflow-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-muted-foreground">
                      <th className="pb-2 pr-3">Timestamp</th>
                      <th className="pb-2 pr-3">Action</th>
                      <th className="pb-2 pr-3">Actor</th>
                      <th className="pb-2 pr-3">Entity</th>
                      <th className="pb-2">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {bundle.logs.map((entry) => (
                      <tr key={entry.id}>
                        <td className="whitespace-nowrap py-2 pr-3 text-muted-foreground">
                          {new Date(entry.created_at).toLocaleString()}
                        </td>
                        <td className="py-2 pr-3">
                          <Badge variant="outline" className="font-mono text-[11px]">
                            {entry.action}
                          </Badge>
                        </td>
                        <td className="py-2 pr-3 font-medium">{entry.actor_name ?? "System"}</td>
                        <td className="py-2 pr-3 text-muted-foreground">{entry.entity_type}</td>
                        <td className="max-w-md truncate py-2 font-mono text-[11px] text-muted-foreground">
                          {JSON.stringify(entry.metadata)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      </main>

      <PinSwitchModal
        open={pinModalOpen}
        onClose={() => setPinModalOpen(false)}
        onSwitched={() => void reloadNow()}
      />
    </div>
  );
}
