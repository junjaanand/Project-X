"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

export default function WorkspaceRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace("/pos");
  }, [router]);

  return (
    <main className="mx-auto flex min-h-screen max-w-4xl items-center justify-center p-6">
      <p className="text-sm text-muted-foreground">Opening POS counter...</p>
    </main>
  );
}
