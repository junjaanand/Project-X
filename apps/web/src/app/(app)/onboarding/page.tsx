"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  ApiError,
  INDIAN_STATES,
  ModuleFlags,
  OnboardStoreResponse,
  RegistrationType,
  StorePreset,
  apiFetch,
  defaultModulesForPreset,
  getAccessToken,
  refreshAccessToken,
  seedDemoStoreSuite,
  setAccessToken,
} from "@/core/auth/client";

const PRESETS: Array<{
  id: StorePreset;
  title: string;
  layout: string;
  summary: string;
}> = [
  {
    id: "kirana",
    title: "Kirana / General Retail",
    layout: "counter_grid",
    summary: "Quick tile grid, loose-weight unit conversion, barcode & Udhaar.",
  },
  {
    id: "restaurant",
    title: "Restaurant / Hotel / Café",
    layout: "table_floor",
    summary: "Table map, multi-round KOTs, live kitchen display, recipe stock deduction.",
  },
  {
    id: "medical",
    title: "Medical / Pharmacy",
    layout: "counter_search",
    summary: "F2 salt + brand search, FEFO batch & expiry alerts, strip-to-tablet splitting.",
  },
];

export default function OnboardingPage() {
  const router = useRouter();
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [checkingAuth, setCheckingAuth] = useState(true);

  const [storeName, setStoreName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [stateCode, setStateCode] = useState("27");
  const [registrationType, setRegistrationType] = useState<RegistrationType>("regular");
  const [gstin, setGstin] = useState("");
  const [upiVpa, setUpiVpa] = useState("");
  const [deviceName, setDeviceName] = useState("Counter 1");

  const [preset, setPreset] = useState<StorePreset>("kirana");
  const [modules, setModules] = useState<ModuleFlags>(() => defaultModulesForPreset("kirana"));
  const [gstMode, setGstMode] = useState<"inclusive" | "exclusive">("inclusive");
  const [receiptFormat, setReceiptFormat] = useState<"thermal_58mm" | "thermal_80mm" | "a4_pdf">(
    "thermal_58mm"
  );
  const [serviceCharge, setServiceCharge] = useState("0.00");
  const [tableCount, setTableCount] = useState(6);
  const [ownerPin, setOwnerPin] = useState("");
  const [loadDemoCatalog, setLoadDemoCatalog] = useState(true);

  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [loadingDemoSuite, setLoadingDemoSuite] = useState(false);

  useEffect(() => {
    let active = true;
    async function ensureSession() {
      if (!getAccessToken()) {
        const refreshed = await refreshAccessToken();
        if (!refreshed && active) {
          router.replace("/login");
          return;
        }
      }
      if (active) setCheckingAuth(false);
    }
    void ensureSession();
    return () => {
      active = false;
    };
  }, [router]);

  function pickPreset(nextPreset: StorePreset) {
    setPreset(nextPreset);
    setModules(defaultModulesForPreset(nextPreset));
    if (nextPreset === "restaurant") {
      setGstMode("exclusive");
      setReceiptFormat("thermal_80mm");
    } else if (nextPreset === "medical") {
      setGstMode("inclusive");
      setReceiptFormat("thermal_80mm");
      setServiceCharge("0.00");
    } else {
      setGstMode("inclusive");
      setReceiptFormat("thermal_58mm");
      setServiceCharge("0.00");
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (step < 3) {
      if (step === 1 && storeName.trim().length < 2) {
        setError("Please enter your store name (at least 2 characters).");
        return;
      }
      setError(null);
      setStep((s) => (s === 1 ? 2 : 3));
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const res = await apiFetch<OnboardStoreResponse>("/api/v1/stores/onboard", {
        method: "POST",
        body: JSON.stringify({
          name: storeName,
          legal_name: legalName || null,
          registration_type: registrationType,
          gstin: registrationType === "unregistered" ? null : gstin || null,
          state_code: stateCode,
          upi_vpa: upiVpa || null,
          preset,
          modules,
          gst_mode: gstMode,
          receipt_format: receiptFormat,
          service_charge_percent: modules.table_kot ? serviceCharge : "0.00",
          initial_table_count: modules.table_kot ? tableCount : 0,
          device_name: deviceName || "Counter 1",
          owner_pin: ownerPin || null,
          load_demo_catalog: loadDemoCatalog,
        }),
      });
      setAccessToken(res.access_token);
      router.push("/workspace");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to configure store.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleLoadDemoSuite() {
    setError(null);
    setLoadingDemoSuite(true);
    try {
      await seedDemoStoreSuite();
      router.push("/workspace");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load demo store suite.");
    } finally {
      setLoadingDemoSuite(false);
    }
  }

  if (checkingAuth) {
    return (
      <main className="mx-auto flex min-h-screen max-w-2xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Verifying session...</p>
      </main>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-3xl flex-col justify-center gap-6 px-6 py-10">
      <div className="flex items-center justify-between">
        <div>
          <Badge variant="outline">Store Setup Wizard</Badge>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">
            Configure Your Store Engine
          </h1>
          <p className="text-sm text-muted-foreground">
            Step {step} of 3 — auto-seeds units, GST 2.0 slabs (0/5/18/40%), and invoice series.
          </p>
        </div>
        <div className="flex gap-1.5">
          {[1, 2, 3].map((n) => (
            <span
              key={n}
              className={`h-2.5 w-8 rounded-full ${step >= n ? "bg-primary" : "bg-muted"}`}
            />
          ))}
        </div>
      </div>

      <Card className="border-primary/30 bg-primary/5">
        <CardContent className="flex flex-col justify-between gap-4 py-4 sm:flex-row sm:items-center">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Badge>One-Click Showcase</Badge>
              <span className="text-sm font-semibold">Explore All 3 Store Skins Immediately</span>
            </div>
            <p className="text-xs text-muted-foreground">
              Creates Demo Kirana Store, Demo Spice Kitchen (live Table T2 KOT), and Demo MedPlus
              Pharmacy (FEFO batches + Rx sale) so you can switch skins from the header.
            </p>
          </div>
          <Button
            type="button"
            data-testid="load-demo-suite-btn"
            disabled={loadingDemoSuite || submitting}
            onClick={() => void handleLoadDemoSuite()}
            className="shrink-0"
          >
            {loadingDemoSuite ? "Seeding 3 Demo Stores..." : "Load Demo Store Data"}
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            {step === 1
              ? "1. Store Identity & Tax Registration"
              : step === 2
                ? "2. Choose Your Primary Store Skin"
                : "3. Modules, Billing Rules & Counter PIN"}
          </CardTitle>
          <CardDescription>
            {step === 1
              ? "Determines whether bills print as GST Tax Invoices, Bills of Supply, or Retail Receipts."
              : step === 2
                ? "Everything runs on one engine—your preset selects the default layout and starter modules."
                : "Fine-tune active modules before auto-seeding your store database."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5">
            {step === 1 && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="storeName">Store Name *</Label>
                  <Input
                    id="storeName"
                    required
                    minLength={2}
                    placeholder="Shree Ganesh Kirana / Spice Garden Café"
                    value={storeName}
                    onChange={(e) => setStoreName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="legalName">Legal Entity Name (Optional)</Label>
                  <Input
                    id="legalName"
                    placeholder="Shree Ganesh Enterprises"
                    value={legalName}
                    onChange={(e) => setLegalName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="stateCode">Home State (for CGST/SGST vs IGST)</Label>
                  <select
                    id="stateCode"
                    value={stateCode}
                    onChange={(e) => setStateCode(e.target.value)}
                    className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-xs"
                  >
                    {INDIAN_STATES.map((s) => (
                      <option key={s.code} value={s.code}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="regType">GST Registration Type</Label>
                  <select
                    id="regType"
                    value={registrationType}
                    onChange={(e) => setRegistrationType(e.target.value as RegistrationType)}
                    className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-xs"
                  >
                    <option value="regular">Regular GST — Issues Tax Invoice</option>
                    <option value="composition">Composition Scheme — Issues Bill of Supply</option>
                    <option value="unregistered">Unregistered — Issues Plain Retail Receipt</option>
                  </select>
                </div>
                {registrationType !== "unregistered" && (
                  <div className="space-y-1.5">
                    <Label htmlFor="gstin">GSTIN (15 chars, optional now)</Label>
                    <Input
                      id="gstin"
                      maxLength={15}
                      placeholder="27ABCDE1234F1Z5"
                      value={gstin}
                      onChange={(e) => setGstin(e.target.value.toUpperCase())}
                    />
                  </div>
                )}
                <div className="space-y-1.5">
                  <Label htmlFor="upiVpa">Shop UPI ID (for QR on bills)</Label>
                  <Input
                    id="upiVpa"
                    placeholder="myshop@okaxis"
                    value={upiVpa}
                    onChange={(e) => setUpiVpa(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="deviceName">Primary Counter Device Name</Label>
                  <Input
                    id="deviceName"
                    value={deviceName}
                    onChange={(e) => setDeviceName(e.target.value)}
                  />
                </div>
              </div>
            )}

            {step === 2 && (
              <div className="grid gap-3 sm:grid-cols-3">
                {PRESETS.map((p) => {
                  const selected = preset === p.id;
                  return (
                    <button
                      type="button"
                      key={p.id}
                      onClick={() => pickPreset(p.id)}
                      className={`flex flex-col items-start gap-2 rounded-lg border p-4 text-left transition ${
                        selected
                          ? "border-primary bg-primary/5 ring-2 ring-primary/20"
                          : "border-border hover:bg-muted/50"
                      }`}
                    >
                      <div className="flex w-full items-center justify-between gap-2">
                        <span className="font-medium">{p.title}</span>
                        {selected && <Badge>Selected</Badge>}
                      </div>
                      <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                        {p.layout}
                      </code>
                      <p className="text-xs text-muted-foreground">{p.summary}</p>
                    </button>
                  );
                })}
              </div>
            )}

            {step === 3 && (
              <div className="space-y-5">
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    { key: "table_kot", label: "Table Floor & Kitchen KOT" },
                    { key: "recipe_deduction", label: "Recipe Ingredient Stock Deduction" },
                    { key: "batch_expiry", label: "FEFO Batch & Expiry Tracking" },
                    { key: "unit_splitting", label: "Unit Splitting (kg/g, strip/tab)" },
                    { key: "udhaar_credit", label: "Customer Udhaar Khata" },
                  ].map((item) => {
                    const k = item.key as keyof ModuleFlags;
                    return (
                      <div
                        key={item.key}
                        className="flex items-center justify-between rounded-md border px-3 py-2.5"
                      >
                        <Label htmlFor={`mod-${item.key}`} className="cursor-pointer text-sm">
                          {item.label}
                        </Label>
                        <Switch
                          id={`mod-${item.key}`}
                          checked={modules[k]}
                          onCheckedChange={(checked) =>
                            setModules((prev) => ({ ...prev, [k]: checked }))
                          }
                        />
                      </div>
                    );
                  })}
                </div>

                <div className="grid gap-4 sm:grid-cols-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="gstMode">Tax Pricing Mode</Label>
                    <select
                      id="gstMode"
                      value={gstMode}
                      onChange={(e) => setGstMode(e.target.value as "inclusive" | "exclusive")}
                      className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm"
                    >
                      <option value="inclusive">Tax Inclusive (MRP)</option>
                      <option value="exclusive">Tax Exclusive (+GST)</option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="receiptFormat">Receipt Format</Label>
                    <select
                      id="receiptFormat"
                      value={receiptFormat}
                      onChange={(e) =>
                        setReceiptFormat(
                          e.target.value as "thermal_58mm" | "thermal_80mm" | "a4_pdf"
                        )
                      }
                      className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm"
                    >
                      <option value="thermal_58mm">Thermal 58 mm</option>
                      <option value="thermal_80mm">Thermal 80 mm</option>
                      <option value="a4_pdf">A4 Tax Invoice PDF</option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="ownerPin">Owner Quick PIN (4 digits, opt.)</Label>
                    <Input
                      id="ownerPin"
                      maxLength={4}
                      pattern="\d{4}"
                      placeholder="1234"
                      value={ownerPin}
                      onChange={(e) => setOwnerPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
                    />
                  </div>
                </div>

                <div className="flex items-center justify-between rounded-md border bg-muted/20 px-3 py-2.5">
                  <div>
                    <Label htmlFor="demoToggle" className="cursor-pointer text-sm font-medium">
                      Load 20 Realistic Demo Items ({preset})
                    </Label>
                    <p className="text-xs text-muted-foreground">
                      Pre-populates products, HSN codes, unit conversions, and recipes so you can
                      explore immediately.
                    </p>
                  </div>
                  <Switch
                    id="demoToggle"
                    checked={loadDemoCatalog}
                    onCheckedChange={setLoadDemoCatalog}
                  />
                </div>

                {modules.table_kot && (
                  <div className="grid gap-4 rounded-md border bg-muted/30 p-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="tableCount">Initial Floor Tables to Seed</Label>
                      <Input
                        id="tableCount"
                        type="number"
                        min={1}
                        max={50}
                        value={tableCount}
                        onChange={(e) => setTableCount(Number(e.target.value) || 0)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="serviceCharge">Service Charge % (0.00 default)</Label>
                      <Input
                        id="serviceCharge"
                        value={serviceCharge}
                        onChange={(e) => setServiceCharge(e.target.value)}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {error && (
              <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                {error}
              </p>
            )}

            <div className="flex items-center justify-between pt-2">
              <Button
                type="button"
                variant="outline"
                disabled={step === 1 || submitting}
                onClick={() => setStep((s) => (s === 3 ? 2 : 1))}
              >
                Back
              </Button>
              {step < 3 ? (
                <Button
                  key="step-continue-btn"
                  type="button"
                  onClick={() => {
                    if (step === 1 && storeName.trim().length < 2) {
                      setError("Please enter your store name (at least 2 characters).");
                      return;
                    }
                    setError(null);
                    setStep((s) => (s === 1 ? 2 : 3));
                  }}
                >
                  Continue
                </Button>
              ) : (
                <Button key="step-launch-btn" type="submit" disabled={submitting}>
                  {submitting ? "Seeding Store..." : "Launch Configured Store"}
                </Button>
              )}
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
