"use client";

import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LayoutProps } from "@/core/module-registry/types";

export function DeferredSkinCard({ store }: LayoutProps) {
  const enabledModules = Object.entries(store.config.modules)
    .filter(([, on]) => on)
    .map(([name]) => name);

  return (
    <div className="mx-auto max-w-3xl p-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>{store.config.store_type}</Badge>
            <Badge variant="outline">Layout: {store.config.layout}</Badge>
          </div>
          <CardTitle className="mt-2">Skin Scheduled in Next Milestone</CardTitle>
          <CardDescription>
            Store &ldquo;{store.name}&rdquo; is configured for{" "}
            <code className="font-mono">{store.config.layout}</code>. While{" "}
            <code className="font-mono">counter_grid</code> is live today,{" "}
            <code className="font-mono">table_floor</code> (Days 9–10) and{" "}
            <code className="font-mono">counter_search</code> (Day 13) mount automatically via the
            same layout registry once shipped.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {enabledModules.map((mod) => (
              <Badge key={mod} variant="secondary">
                {mod}
              </Badge>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button nativeButton={false} render={<Link href="/catalog" />}>
              Manage Catalog
            </Button>
            <Button nativeButton={false} variant="outline" render={<Link href="/workspace" />}>
              Back to Workspace
            </Button>
            <Button nativeButton={false} variant="outline" render={<Link href="/onboarding" />}>
              Onboard Kirana Test Store
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
