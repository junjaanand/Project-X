export async function GET() {
  const internalUrl = (process.env.API_INTERNAL_URL || "http://127.0.0.1:8001").replace(/\/+$/, "");
  let backendPort = "8001";
  let backendSecure = false;
  try {
    const parsed = new URL(internalUrl);
    backendPort = parsed.port || (parsed.protocol === "https:" ? "443" : "80");
    backendSecure = parsed.protocol === "https:";
  } catch {
    // keep defaults
  }

  return Response.json({
    publicWsUrl: process.env.NEXT_PUBLIC_WS_URL || null,
    backendPort,
    backendSecure,
  });
}
