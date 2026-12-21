"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { type ApiHealthResponse, formatDbStatusLabel } from "@/lib/health";

async function fetchHealth(): Promise<{
  health: ApiHealthResponse | null;
  error: string | null;
}> {
  try {
    const res = await fetch("/api/v1/health", { cache: "no-store" });
    const data = (await res.json()) as ApiHealthResponse;
    return { health: data, error: null };
  } catch {
    return {
      health: null,
      error: "FastAPI backend is offline (start uvicorn on port 8000)",
    };
  }
}

export function SystemHealthCard() {
  const [health, setHealth] = useState<ApiHealthResponse | null>(null);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    const result = await fetchHealth();
    setHealth(result.health);
    setFetchError(result.error);
    setLoading(false);
  }, []);

  useEffect(() => {
    let active = true;
    void fetchHealth().then((result) => {
      if (!active) return;
      setHealth(result.health);
      setFetchError(result.error);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  const badgeVariant =
    health?.db === "ok" && health.rls_enforced
      ? "default"
      : fetchError || health?.db === "unreachable"
        ? "destructive"
        : "secondary";

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <div>
          <CardTitle>Central Engine &amp; Neon Postgres Status</CardTitle>
          <CardDescription>
            Same-origin proxy check to FastAPI <code className="font-mono">/api/v1/health</code>
          </CardDescription>
        </div>
        <Badge variant={badgeVariant}>
          {loading
            ? "Checking..."
            : fetchError
              ? "API Offline"
              : health?.db === "ok" && health.rls_enforced
                ? "Healthy + RLS"
                : "API Online"}
        </Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-muted-foreground">
          {fetchError ?? formatDbStatusLabel(health)}
        </p>
        <Button onClick={() => void refresh()} variant="outline" size="sm" disabled={loading}>
          {loading ? "Checking..." : "Re-check"}
        </Button>
      </CardContent>
    </Card>
  );
}
