"use client";

import { KeyRound, Lock, ShieldCheck, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AuthTokenResponse, apiFetch, setAccessToken } from "@/core/auth/client";
import { t } from "@/core/i18n/messages";
import { PinContextResponse, PinStaffOption } from "@/core/reports/types";
import { useStoreConfig } from "@/core/store-config/context";

interface PinSwitchModalProps {
  open: boolean;
  onClose: () => void;
  onSwitched?: (res: AuthTokenResponse) => void;
}

const KEYPAD_KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "CLEAR", "0", "DEL"] as const;

export function PinSwitchModal({ open, onClose, onSwitched }: PinSwitchModalProps) {
  const { refreshStore } = useStoreConfig();

  const [ctx, setCtx] = useState<PinContextResponse | null>(null);
  const [selectedId, setSelectedId] = useState<string>("");
  const [pin, setPin] = useState<string>("");
  const [loadingList, setLoadingList] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const load = () => {
      setLoadingList(true);
      setError(null);
      setPin("");
      void apiFetch<PinContextResponse>("/api/v1/auth/pin-staff")
        .then((res) => {
          if (!active) return;
          setCtx(res);
          const candidate =
            res.staff.find(
              (s) => s.user_id !== res.current_user_id && s.has_pin && !s.is_locked
            ) ??
            res.staff.find((s) => s.has_pin && !s.is_locked) ??
            res.staff[0];
          setSelectedId(candidate?.membership_id ?? "");
        })
        .catch((err) => {
          if (!active) return;
          setError(err instanceof Error ? err.message : "Failed to load staff roster.");
        })
        .finally(() => {
          if (!active) return;
          setLoadingList(false);
        });
    };
    const timer = window.setTimeout(load, 0);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open]);

  const handleSubmit = useCallback(async () => {
    if (!selectedId || pin.length !== 4 || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiFetch<AuthTokenResponse>("/api/v1/auth/pin-switch", {
        method: "POST",
        body: JSON.stringify({
          membership_id: selectedId,
          pin,
          device_id: ctx?.device_id ?? undefined,
        }),
      });
      setAccessToken(res.access_token);
      await refreshStore();
      setPin("");
      onSwitched?.(res);
      onClose();
    } catch (err) {
      setPin("");
      setError(err instanceof Error ? err.message : "PIN verification failed.");
    } finally {
      setSubmitting(false);
    }
  }, [selectedId, pin, submitting, ctx, refreshStore, onSwitched, onClose]);

  const handleKeyPress = useCallback(
    (key: string) => {
      if (submitting) return;
      if (key === "CLEAR") {
        setPin("");
        setError(null);
        return;
      }
      if (key === "DEL") {
        setPin((prev) => prev.slice(0, -1));
        return;
      }
      if (/^\d$/.test(key)) {
        setError(null);
        setPin((prev) => (prev.length < 4 ? prev + key : prev));
      }
    },
    [submitting]
  );

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "Backspace") {
        e.preventDefault();
        handleKeyPress("DEL");
      } else if (e.key === "Enter") {
        if (pin.length === 4) {
          e.preventDefault();
          void handleSubmit();
        }
      } else if (/^\d$/.test(e.key)) {
        e.preventDefault();
        handleKeyPress(e.key);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose, handleKeyPress, handleSubmit, pin.length]);

  if (!open || typeof document === "undefined") return null;

  const selectedMember: PinStaffOption | undefined = ctx?.staff.find(
    (s) => s.membership_id === selectedId
  );
  const canSubmit =
    Boolean(selectedMember?.has_pin) &&
    !selectedMember?.is_locked &&
    Boolean(ctx?.device_id) &&
    pin.length === 4 &&
    !submitting;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={t("pin.title")}
      data-testid="pin-switch-modal"
    >
      <div className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-xl border border-border bg-background p-5 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <KeyRound className="h-5 w-5 text-emerald-700" />
              {t("pin.title")}
            </h2>
            <p className="mt-1 text-xs text-muted-foreground">{t("pin.subtitle")}</p>
          </div>
          <Button type="button" variant="ghost" size="sm" onClick={onClose} aria-label="Close">
            <X className="h-4 w-4" />
          </Button>
        </div>

        {ctx && (
          <div className="mt-3 flex items-center justify-between rounded-md bg-muted/50 px-3 py-2 text-xs">
            <span className="text-muted-foreground">Active staff:</span>
            <span className="font-medium">
              {ctx.current_user_name} ({ctx.current_role})
            </span>
          </div>
        )}

        {ctx && !ctx.device_id && (
          <div className="mt-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {t("pin.noDeviceWarning")}
          </div>
        )}

        <div className="mt-4">
          <div className="mb-1.5 text-xs font-medium text-muted-foreground">Select Staff</div>
          {loadingList ? (
            <div className="py-4 text-center text-xs text-muted-foreground">
              Loading staff members...
            </div>
          ) : !ctx || ctx.staff.length === 0 ? (
            <div className="rounded-md border border-dashed p-3 text-xs text-muted-foreground">
              {t("pin.noStaff")}
            </div>
          ) : (
            <div className="grid max-h-40 grid-cols-1 gap-1.5 overflow-y-auto pr-1">
              {ctx.staff.map((member) => {
                const active = member.membership_id === selectedId;
                return (
                  <button
                    key={member.membership_id}
                    type="button"
                    data-testid={`pin-staff-opt-${member.role}`}
                    onClick={() => {
                      setSelectedId(member.membership_id);
                      setPin("");
                      setError(null);
                    }}
                    className={`flex items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                      active
                        ? "border-emerald-600 bg-emerald-50/70 font-medium"
                        : "border-border hover:bg-muted/50"
                    }`}
                  >
                    <div>
                      <div>{member.full_name}</div>
                      <div className="text-xs capitalize text-muted-foreground">
                        {member.role.replace("_", " ")}
                      </div>
                    </div>
                    <div className="flex items-center gap-1">
                      {member.is_locked ? (
                        <Badge variant="destructive" className="gap-1 text-[10px]">
                          <Lock className="h-3 w-3" />
                          {t("pin.lockedBadge")}
                        </Badge>
                      ) : !member.has_pin ? (
                        <Badge variant="outline" className="text-[10px]">
                          {t("pin.noPinBadge")}
                        </Badge>
                      ) : (
                        <Badge variant="secondary" className="gap-1 text-[10px]">
                          <ShieldCheck className="h-3 w-3" />
                          PIN Ready
                        </Badge>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="mt-4">
          <div className="flex justify-center gap-3 py-2" aria-label="Entered PIN digits">
            {[0, 1, 2, 3].map((idx) => (
              <div
                key={idx}
                className={`flex h-10 w-10 items-center justify-center rounded-lg border text-lg font-bold ${
                  idx < pin.length
                    ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                    : "border-border bg-muted/20 text-muted-foreground"
                }`}
              >
                {idx < pin.length ? "•" : ""}
              </div>
            ))}
          </div>

          {error && (
            <div
              role="alert"
              data-testid="pin-switch-error"
              className="mt-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {error}
            </div>
          )}

          <div className="mt-3 grid grid-cols-3 gap-2">
            {KEYPAD_KEYS.map((key) => (
              <Button
                key={key}
                type="button"
                variant={key === "CLEAR" || key === "DEL" ? "outline" : "secondary"}
                size="lg"
                className="h-11 text-base font-semibold"
                data-testid={`pin-key-${key}`}
                disabled={submitting}
                onClick={() => handleKeyPress(key)}
              >
                {key === "CLEAR" ? t("pin.clear") : key === "DEL" ? t("pin.backspace") : key}
              </Button>
            ))}
          </div>

          <div className="mt-4 flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose} disabled={submitting}>
              {t("pin.cancel")}
            </Button>
            <Button
              type="button"
              data-testid="pin-submit-btn"
              disabled={!canSubmit}
              onClick={() => void handleSubmit()}
            >
              {submitting ? t("pin.switching") : t("pin.submit")}
            </Button>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
