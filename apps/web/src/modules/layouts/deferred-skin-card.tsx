"use client";

import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { LayoutProps } from "@/core/module-registry/types";

export function DeferredSkinCard({ store }: LayoutProps) {
  return (
    <div className="mx-auto max-w-2xl p-6">
      <Card>
        <CardHeader>
          <CardTitle>Store Layout Needs Configuration</CardTitle>
          <CardDescription>
            Choose Kirana Counter, Restaurant Floor + KDS, or Pharmacy Counter for &ldquo;
            {store.name}&rdquo; in Store Settings.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <Button nativeButton={false} render={<Link href="/settings" />}>
            Open Store Settings
          </Button>
          <Button nativeButton={false} variant="outline" render={<Link href="/catalog" />}>
            Manage Catalog
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
