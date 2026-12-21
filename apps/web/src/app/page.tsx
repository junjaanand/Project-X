import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { SystemHealthCard } from "@/components/system-health-card";

const PLANNED_SKINS = [
  {
    name: "Kirana Retail",
    layout: "counter_grid",
    day: "Days 7–8",
    summary: "Quick tile grid, weight conversions, UPI QR, offline-safe billing.",
  },
  {
    name: "Restaurant & KDS",
    layout: "table_floor",
    day: "Days 9–10",
    summary: "Floor table map, multi-round KOTs, live WebSocket kitchen display, recipes.",
  },
  {
    name: "Medical Store",
    layout: "counter_search",
    day: "Day 13",
    summary: "Salt + brand F2 search, FEFO batch selection, expiry alerts, strip splitting.",
  },
];

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-8 px-6 py-12">
      <header className="flex flex-col gap-4">
        <div className="flex items-center gap-2">
          <Badge variant="outline">Day 2 Ready</Badge>
          <Badge variant="secondary">One Engine, Many Skins</Badge>
        </div>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Project X — Central Composable POS OS
        </h1>
        <p className="max-w-2xl text-base text-muted-foreground">
          Multi-tenant PostgreSQL core with strict{" "}
          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-sm">FORCE RLS</code>{" "}
          isolation, Argon2 + Staff PIN auth, and config-driven store layouts.
        </p>
        <div className="flex flex-wrap gap-3 pt-1">
          <Button nativeButton={false} render={<Link href="/register" />}>
            Create Owner Account
          </Button>
          <Button nativeButton={false} variant="outline" render={<Link href="/login" />}>
            Sign In
          </Button>
          <Button nativeButton={false} variant="secondary" render={<Link href="/workspace" />}>
            Open Workspace
          </Button>
        </div>
      </header>

      <SystemHealthCard />

      <section className="grid gap-4 sm:grid-cols-3">
        {PLANNED_SKINS.map((skin) => (
          <Card key={skin.layout}>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-lg">{skin.name}</CardTitle>
                <Badge variant="outline">{skin.day}</Badge>
              </div>
              <CardDescription>
                Layout: <code className="font-mono text-xs">{skin.layout}</code>
              </CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-muted-foreground">{skin.summary}</p>
            </CardContent>
          </Card>
        ))}
      </section>
    </main>
  );
}
