"use client";

import { getAccessToken, refreshAccessToken } from "@/core/auth/client";

export async function downloadAuthorizedPdf(pdfPath: string, filename: string): Promise<void> {
  let token = getAccessToken();
  let res = await fetch(pdfPath, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: "include",
  });
  if (res.status === 401) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      token = refreshed.access_token;
      res = await fetch(pdfPath, {
        headers: { Authorization: `Bearer ${token}` },
        credentials: "include",
      });
    }
  }
  if (!res.ok) {
    throw new Error(`Could not download PDF (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
