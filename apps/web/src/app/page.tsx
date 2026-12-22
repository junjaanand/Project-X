import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const STORE_MODES = [
  {
    id: "kirana",
    name: "Kirana & General Retail",
    tag: "Fast Counter POS",
    summary:
      "Touch product grid, loose weight splits (kg/g), UPI QR bills, customer Udhaar khata, and offline billing.",
  },
  {
    id: "restaurant",
    name: "Restaurants & Cafes",
    tag: "Tables + Live KDS",
    summary:
      "Color-coded floor table map, station-wise KOT rounds, real-time Kitchen Display, and recipe stock tracking.",
  },
  {
    id: "medical",
    name: "Pharmacy & Medical",
    tag: "FEFO + Rx Billing",
    summary:
      "Instant salt & brand search (F2), automatic near-expiry FEFO lots, strip-to-tablet splitting, and Schedule H Rx.",
  },
];

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center gap-8 px-6 py-12">
      <header className="flex flex-col gap-4">
        <div className="flex items-center gap-2">
          <Badge variant="secondary">GST Ready Billing</Badge>
          <Badge variant="outline">Works Offline</Badge>
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-4xl">
          Project X — Smart Billing, Stock &amp; Khata for Your Shop
        </h1>
        <p className="max-w-2xl text-base text-muted-foreground">
          Built for Indian retail counters, dining floors, and pharmacies. Ring GST bills in
          seconds, collect payments via UPI &amp; Udhaar, and keep working even when internet drops.
        </p>
        <div className="flex flex-wrap gap-3 pt-1">
          <Button nativeButton={false} variant="pay" size="lg" render={<Link href="/register" />}>
            Create Store Account
          </Button>
          <Button nativeButton={false} variant="outline" size="lg" render={<Link href="/login" />}>
            Sign In
          </Button>
          <Button nativeButton={false} variant="secondary" size="lg" render={<Link href="/pos" />}>
            Open POS
          </Button>
        </div>
      </header>

      <section className="grid gap-4 sm:grid-cols-3">
        {STORE_MODES.map((mode) => (
          <Card key={mode.id}>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-lg">{mode.name}</CardTitle>
              </div>
              <CardDescription className="font-medium text-primary">{mode.tag}</CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-muted-foreground">{mode.summary}</p>
            </CardContent>
          </Card>
        ))}
      </section>
    </main>
  );
}
