"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ChangeEvent, FormEvent, useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  ActiveStoreDetailsResponse,
  ApiError,
  apiFetch,
  getAccessToken,
  refreshAccessToken,
} from "@/core/auth/client";
import {
  CategoryOut,
  CsvImportResponse,
  DemoSeedResponse,
  HsnLookupOut,
  ProductOut,
  TaxSlabOut,
  UnitConversionOut,
  UnitOut,
} from "@/core/catalog/types";

interface CatalogSnapshot {
  store: ActiveStoreDetailsResponse;
  products: ProductOut[];
  categories: CategoryOut[];
  units: UnitOut[];
  slabs: TaxSlabOut[];
  conversions: UnitConversionOut[];
}

async function fetchCatalogSnapshot(query: string, categoryId: string): Promise<CatalogSnapshot> {
  if (!getAccessToken()) {
    const refreshed = await refreshAccessToken();
    if (!refreshed) {
      throw new ApiError(401, "Session expired");
    }
  }
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (categoryId) params.set("category_id", categoryId);
  const qs = params.toString() ? `?${params.toString()}` : "";

  const [store, products, categories, units, slabs, conversions] = await Promise.all([
    apiFetch<ActiveStoreDetailsResponse>("/api/v1/stores/current"),
    apiFetch<ProductOut[]>(`/api/v1/catalog/products${qs}`),
    apiFetch<CategoryOut[]>("/api/v1/catalog/categories"),
    apiFetch<UnitOut[]>("/api/v1/catalog/units"),
    apiFetch<TaxSlabOut[]>("/api/v1/catalog/tax-slabs"),
    apiFetch<UnitConversionOut[]>("/api/v1/catalog/unit-conversions"),
  ]);
  return { store, products, categories, units, slabs, conversions };
}

export default function CatalogPage() {
  const router = useRouter();
  const [data, setData] = useState<CatalogSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [showCsv, setShowCsv] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);

  // Form fields
  const [name, setName] = useState("");
  const [sku, setSku] = useState("");
  const [barcode, setBarcode] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [newCategoryName, setNewCategoryName] = useState("");
  const [hsnCode, setHsnCode] = useState("");
  const [hsnMatches, setHsnMatches] = useState<HsnLookupOut[]>([]);
  const [saltComp, setSaltComp] = useState("");
  const [drugSchedule, setDrugSchedule] = useState("");
  const [baseUnitId, setBaseUnitId] = useState("");
  const [saleUnitId, setSaleUnitId] = useState("");
  const [purchasePrice, setPurchasePrice] = useState("0.00");
  const [mrp, setMrp] = useState("");
  const [sellingPrice, setSellingPrice] = useState("");
  const [taxSlabId, setTaxSlabId] = useState("");
  const [taxInclusive, setTaxInclusive] = useState(true);
  const [hasBatches, setHasBatches] = useState(false);
  const [imageUrl, setImageUrl] = useState("");
  const [saving, setSaving] = useState(false);

  // CSV fields
  const [csvText, setCsvText] = useState("");
  const [csvResult, setCsvResult] = useState<CsvImportResponse | null>(null);
  const [importing, setImporting] = useState(false);

  const reload = useCallback(
    async (q = search, cat = selectedCategory) => {
      try {
        const snap = await fetchCatalogSnapshot(q, cat);
        setData(snap);
        setError(null);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load catalog.");
      } finally {
        setLoading(false);
      }
    },
    [router, search, selectedCategory]
  );

  useEffect(() => {
    let active = true;
    void fetchCatalogSnapshot("", "")
      .then((snap) => {
        if (!active) return;
        setData(snap);
        const pcs = snap.units.find((u) => u.code === "pcs") ?? snap.units[0];
        const gst5 = snap.slabs.find((s) => Number(s.rate_percent) === 5) ?? snap.slabs[0];
        if (pcs) {
          setBaseUnitId(pcs.id);
          setSaleUnitId(pcs.id);
        }
        if (gst5) setTaxSlabId(gst5.id);
        setLoading(false);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load catalog.");
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  function openNewProductForm() {
    if (!data) return;
    setEditingId(null);
    setName("");
    setSku("");
    setBarcode("");
    setCategoryId("");
    setHsnCode("");
    setHsnMatches([]);
    setSaltComp("");
    setDrugSchedule("");
    const pcs = data.units.find((u) => u.code === "pcs") ?? data.units[0];
    const gst5 = data.slabs.find((s) => Number(s.rate_percent) === 5) ?? data.slabs[0];
    setBaseUnitId(pcs?.id ?? "");
    setSaleUnitId(pcs?.id ?? "");
    setPurchasePrice("0.00");
    setMrp("");
    setSellingPrice("");
    setTaxSlabId(gst5?.id ?? "");
    setTaxInclusive(data.store.config.billing.gst_mode === "inclusive");
    setHasBatches(data.store.config.modules.batch_expiry);
    setImageUrl("");
    setShowForm(true);
  }

  function openEditProduct(p: ProductOut) {
    setEditingId(p.id);
    setName(p.name);
    setSku(p.sku ?? "");
    setBarcode(p.barcode ?? "");
    setCategoryId(p.category_id ?? "");
    setHsnCode(p.hsn_sac_code ?? "");
    setHsnMatches([]);
    setSaltComp(p.salt_composition ?? "");
    setDrugSchedule(p.drug_schedule ?? "");
    setBaseUnitId(p.base_unit_id);
    setSaleUnitId(p.sale_unit_id);
    setPurchasePrice(p.purchase_price);
    setMrp(p.mrp ?? "");
    setSellingPrice(p.selling_price);
    setTaxSlabId(p.tax_slab_id);
    setTaxInclusive(p.tax_inclusive);
    setHasBatches(p.has_batches);
    setImageUrl(p.image_url ?? "");
    setShowForm(true);
  }

  async function lookupHsn(query: string) {
    setHsnCode(query);
    if (query.trim().length < 2) {
      setHsnMatches([]);
      return;
    }
    try {
      const matches = await apiFetch<HsnLookupOut[]>(
        `/api/v1/catalog/hsn-lookup?q=${encodeURIComponent(query.trim())}`
      );
      setHsnMatches(matches.slice(0, 5));
    } catch {
      setHsnMatches([]);
    }
  }

  async function handleAddCategory() {
    if (!newCategoryName.trim()) return;
    try {
      const created = await apiFetch<CategoryOut>("/api/v1/catalog/categories", {
        method: "POST",
        body: JSON.stringify({ name: newCategoryName.trim() }),
      });
      setNewCategoryName("");
      setCategoryId(created.id);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add category.");
    }
  }

  async function handleSaveProduct(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const body = {
        category_id: categoryId || null,
        sku: sku || null,
        barcode: barcode || null,
        name,
        hsn_sac_code: hsnCode || null,
        salt_composition: saltComp || null,
        drug_schedule: drugSchedule || null,
        base_unit_id: baseUnitId,
        sale_unit_id: saleUnitId,
        purchase_price: purchasePrice || "0.00",
        mrp: mrp || null,
        selling_price: sellingPrice,
        tax_slab_id: taxSlabId,
        tax_inclusive: taxInclusive,
        has_batches: hasBatches,
        image_url: imageUrl || null,
      };
      if (editingId) {
        await apiFetch<ProductOut>(`/api/v1/catalog/products/${editingId}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        setNotice(`Updated "${name}".`);
      } else {
        await apiFetch<ProductOut>("/api/v1/catalog/products", {
          method: "POST",
          body: JSON.stringify(body),
        });
        setNotice(`Added "${name}".`);
      }
      setShowForm(false);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save product.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSeedDemo() {
    setError(null);
    try {
      const res = await apiFetch<DemoSeedResponse>("/api/v1/catalog/seed-demo", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setNotice(
        `Seeded ${res.preset}: +${res.products_created} products, +${res.categories_created} categories, +${res.conversions_created} conversions, +${res.recipes_created} recipes.`
      );
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo seeding failed.");
    }
  }

  async function handleCsvFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setCsvText(text);
  }

  async function handleCsvImport(e: FormEvent) {
    e.preventDefault();
    if (!csvText.trim()) return;
    setImporting(true);
    setError(null);
    try {
      const res = await apiFetch<CsvImportResponse>("/api/v1/catalog/import-csv", {
        method: "POST",
        body: JSON.stringify({ csv_text: csvText }),
      });
      setCsvResult(res);
      setNotice(`CSV import finished: ${res.imported_count} imported, ${res.skipped_count} errors.`);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "CSV import failed.");
    } finally {
      setImporting(false);
    }
  }

  if (loading || !data) {
    return (
      <main className="mx-auto flex min-h-screen max-w-6xl items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">{error ?? "Loading store catalog..."}</p>
      </main>
    );
  }

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-6 py-8">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b pb-5">
        <div>
          <div className="flex items-center gap-2">
            <Badge>{data.store.config.store_type}</Badge>
            <Badge variant="outline">{data.products.length} Products</Badge>
            <Badge variant="secondary">{data.conversions.length} Unit Conversions</Badge>
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">
            {data.store.name} — Catalog &amp; Recipes
          </h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/pos" />}>
            POS Counter
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/purchases" />}>
            Purchases &amp; Stock
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/returns" />}>
            Returns &amp; Bills
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/parties" />}>
            Parties &amp; Udhaar
          </Button>
          <Button nativeButton={false} variant="outline" size="sm" render={<Link href="/workspace" />}>
            Workspace
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void handleSeedDemo()}>
            Load 20 Demo Items
          </Button>
          <Button variant="outline" size="sm" onClick={() => setShowCsv((v) => !v)}>
            {showCsv ? "Hide CSV Import" : "Import CSV"}
          </Button>
          <Button size="sm" onClick={openNewProductForm}>
            + Add Product
          </Button>
        </div>
      </header>

      {notice && (
        <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive">
          {error}
        </div>
      )}

      {showCsv && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Bulk CSV Catalog Import</CardTitle>
                <CardDescription>
                  Supports 100+ rows with per-row error reporting and HSN tax auto-matching.
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="link"
                size="sm"
                onClick={() => {
                  window.open("/api/v1/catalog/csv-template", "_blank", "noopener,noreferrer");
                }}
              >
                Download Sample CSV Template
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={(e) => void handleCsvImport(e)} className="space-y-3">
              <div className="space-y-1.5">
                <Label htmlFor="csvFile">Upload CSV File</Label>
                <Input id="csvFile" type="file" accept=".csv,text/csv" onChange={(e) => void handleCsvFile(e)} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="csvPaste">Or Paste CSV Text</Label>
                <textarea
                  id="csvPaste"
                  rows={5}
                  value={csvText}
                  onChange={(e) => setCsvText(e.target.value)}
                  placeholder="name,sku,barcode,category,hsn_sac_code,...,selling_price,tax_rate"
                  className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs"
                />
              </div>
              <Button type="submit" disabled={importing || !csvText.trim()}>
                {importing ? "Importing..." : "Run CSV Import"}
              </Button>
            </form>

            {csvResult && (
              <div className="space-y-2 rounded-md border p-3 text-sm">
                <div>
                  Total: <strong>{csvResult.total_rows}</strong> · Imported:{" "}
                  <strong className="text-emerald-600">{csvResult.imported_count}</strong> · Errors:{" "}
                  <strong className="text-destructive">{csvResult.skipped_count}</strong>
                </div>
                {csvResult.errors.length > 0 && (
                  <ul className="max-h-40 space-y-1 overflow-auto text-xs text-destructive">
                    {csvResult.errors.map((errRow) => (
                      <li key={`${errRow.row}-${errRow.error}`}>
                        Row {errRow.row} ({errRow.sku ?? errRow.name ?? "unnamed"}): {errRow.error}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {showForm && (
        <Card>
          <CardHeader>
            <CardTitle>{editingId ? "Edit Product" : "Add Product"}</CardTitle>
            <CardDescription>
              Enter an HSN/SAC code to auto-suggest its GST 2.0 slab from the master list.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleSaveProduct(e)} className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="prodName">Product / Dish Name *</Label>
                <Input
                  id="prodName"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Parle-G Gold / Masala Dosa / Dolo 650"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="prodSku">SKU (Optional)</Label>
                <Input id="prodSku" value={sku} onChange={(e) => setSku(e.target.value)} />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="prodBarcode">Barcode</Label>
                <Input
                  id="prodBarcode"
                  value={barcode}
                  onChange={(e) => setBarcode(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="prodCat">Category</Label>
                <div className="flex gap-2">
                  <select
                    id="prodCat"
                    value={categoryId}
                    onChange={(e) => setCategoryId(e.target.value)}
                    className="h-9 flex-1 rounded-md border border-input bg-background px-2 text-sm"
                  >
                    <option value="">Uncategorized</option>
                    {data.categories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex gap-1.5 pt-1">
                  <Input
                    placeholder="New category..."
                    value={newCategoryName}
                    onChange={(e) => setNewCategoryName(e.target.value)}
                    className="h-7 text-xs"
                  />
                  <Button type="button" size="xs" variant="outline" onClick={() => void handleAddCategory()}>
                    Add
                  </Button>
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="prodHsn">HSN / SAC Code</Label>
                <Input
                  id="prodHsn"
                  value={hsnCode}
                  onChange={(e) => void lookupHsn(e.target.value)}
                  placeholder="e.g. 3004, 190531, 996331"
                />
                {hsnMatches.length > 0 && (
                  <div className="rounded-md border bg-muted/40 p-1.5 text-xs">
                    {hsnMatches.map((m) => (
                      <button
                        key={m.hsn_code}
                        type="button"
                        onClick={() => {
                          setHsnCode(m.hsn_code);
                          if (m.matching_tax_slab_id) setTaxSlabId(m.matching_tax_slab_id);
                          setHsnMatches([]);
                        }}
                        className="block w-full rounded px-2 py-1 text-left hover:bg-muted"
                      >
                        <strong>{m.hsn_code}</strong> ({m.rate_percent}%) — {m.description}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="baseUnit">Base Unit</Label>
                <select
                  id="baseUnit"
                  value={baseUnitId}
                  onChange={(e) => setBaseUnitId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                >
                  {data.units.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.code} ({u.name})
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="saleUnit">Sale Unit</Label>
                <select
                  id="saleUnit"
                  value={saleUnitId}
                  onChange={(e) => setSaleUnitId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                >
                  {data.units.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.code} ({u.name})
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="taxSlab">GST Slab</Label>
                <select
                  id="taxSlab"
                  value={taxSlabId}
                  onChange={(e) => setTaxSlabId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                >
                  {data.slabs.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.rate_percent}%)
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="sellPrice">Selling Price (₹) *</Label>
                <Input
                  id="sellPrice"
                  required
                  value={sellingPrice}
                  onChange={(e) => setSellingPrice(e.target.value)}
                  placeholder="45.00"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="purPrice">Purchase Cost (₹)</Label>
                <Input
                  id="purPrice"
                  value={purchasePrice}
                  onChange={(e) => setPurchasePrice(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="mrp">MRP (₹, Optional)</Label>
                <Input id="mrp" value={mrp} onChange={(e) => setMrp(e.target.value)} />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="salt">Salt Composition (Medical, Optional)</Label>
                <Input
                  id="salt"
                  value={saltComp}
                  onChange={(e) => setSaltComp(e.target.value)}
                  placeholder="Paracetamol 650mg"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="sched">Drug Schedule (e.g. H / H1)</Label>
                <Input
                  id="sched"
                  value={drugSchedule}
                  onChange={(e) => setDrugSchedule(e.target.value)}
                />
              </div>

              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="imgUrl">Image URL (Optional)</Label>
                <Input
                  id="imgUrl"
                  value={imageUrl}
                  onChange={(e) => setImageUrl(e.target.value)}
                  placeholder="https://..."
                />
              </div>

              <div className="flex items-center gap-6 sm:col-span-3">
                <div className="flex items-center gap-2">
                  <Switch id="taxIncl" checked={taxInclusive} onCheckedChange={setTaxInclusive} />
                  <Label htmlFor="taxIncl">Tax Inclusive</Label>
                </div>
                <div className="flex items-center gap-2">
                  <Switch id="hasBatches" checked={hasBatches} onCheckedChange={setHasBatches} />
                  <Label htmlFor="hasBatches">Batch &amp; Expiry Tracked</Label>
                </div>
              </div>

              <div className="flex gap-2 sm:col-span-3">
                <Button type="submit" disabled={saving}>
                  {saving ? "Saving..." : editingId ? "Update Product" : "Save Product"}
                </Button>
                <Button type="button" variant="outline" onClick={() => setShowForm(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Input
          placeholder="Search by product name, SKU, barcode, salt composition, or HSN..."
          value={search}
          onChange={(e) => {
            const val = e.target.value;
            setSearch(val);
            void reload(val, selectedCategory);
          }}
          className="max-w-md"
        />
        <select
          aria-label="Filter by category"
          value={selectedCategory}
          onChange={(e) => {
            const val = e.target.value;
            setSelectedCategory(val);
            void reload(search, val);
          }}
          className="h-9 rounded-md border border-input bg-background px-3 text-sm"
        >
          <option value="">All Categories</option>
          {data.categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>

      <Card>
        <CardContent className="overflow-x-auto p-0">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-4 py-3">Item</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">HSN / Tax</th>
                <th className="px-4 py-3">Units</th>
                <th className="px-4 py-3 text-right">Price</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {data.products.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-muted-foreground">
                    No products yet. Click <strong>Load 20 Demo Items</strong> or{" "}
                    <strong>+ Add Product</strong> to get started.
                  </td>
                </tr>
              ) : (
                data.products.map((p) => (
                  <tr key={p.id} className="hover:bg-muted/20">
                    <td className="px-4 py-3">
                      <div className="font-medium">{p.name}</div>
                      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                        {p.sku && <code className="font-mono">{p.sku}</code>}
                        {p.salt_composition && <span>· {p.salt_composition}</span>}
                        {p.drug_schedule && (
                          <Badge variant="destructive" className="text-[10px]">
                            Sch {p.drug_schedule}
                          </Badge>
                        )}
                        {p.recipe && (
                          <Badge variant="secondary" className="text-[10px]">
                            Recipe ({p.recipe.items.length} ing.)
                          </Badge>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{p.category_name ?? "—"}</td>
                    <td className="px-4 py-3">
                      <div className="font-mono text-xs">{p.hsn_sac_code ?? "—"}</div>
                      <div className="text-xs text-muted-foreground">
                        {p.tax_rate_percent}% ({p.tax_inclusive ? "incl." : "excl."})
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      {p.sale_unit_code}
                      {p.sale_unit_code !== p.base_unit_code ? ` -> ${p.base_unit_code}` : ""}
                    </td>
                    <td className="px-4 py-3 text-right font-mono font-medium">
                      ₹{p.selling_price}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button variant="ghost" size="xs" onClick={() => openEditProduct(p)}>
                        Edit
                      </Button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </main>
  );
}
