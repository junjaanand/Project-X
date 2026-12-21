import { NextRequest } from "next/server";

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
]);

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<Response> {
  const { path } = await context.params;
  const segments = path.filter((seg) => seg.length > 0);
  for (const seg of segments) {
    if (seg === "." || seg === ".." || seg.includes("\\") || seg.includes("@")) {
      return Response.json(
        { status: "bad_request", detail: "Invalid API proxy path segment." },
        { status: 400 }
      );
    }
  }
  const apiBase = (process.env.API_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const encodedPath = segments.map((s) => encodeURIComponent(s)).join("/");
  const targetUrl = `${apiBase}/api/${encodedPath}${req.nextUrl.search}`;
  try {
    const parsedTarget = new URL(targetUrl);
    const parsedBase = new URL(apiBase);
    if (parsedTarget.origin !== parsedBase.origin) {
      return Response.json({ status: "bad_request", detail: "Invalid proxy target." }, { status: 400 });
    }
  } catch {
    return Response.json({ status: "bad_request", detail: "Invalid proxy configuration." }, { status: 400 });
  }

  const forwardHeaders = new Headers();
  req.headers.forEach((value, key) => {
    if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
      forwardHeaders.set(key, value);
    }
  });

  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  const body = hasBody ? await req.arrayBuffer() : undefined;

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, {
      method: req.method,
      headers: forwardHeaders,
      body,
      redirect: "manual",
    });
  } catch {
    return Response.json(
      { status: "degraded", detail: "Upstream API unreachable" },
      { status: 502 }
    );
  }

  const responseHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!HOP_BY_HOP_HEADERS.has(lower) && lower !== "set-cookie") {
      responseHeaders.append(key, value);
    }
  });
  const setCookies = upstream.headers.getSetCookie?.() ?? [];
  for (const cookie of setCookies) {
    responseHeaders.append("set-cookie", cookie);
  }

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}
export async function POST(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}
export async function PUT(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}
export async function PATCH(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}
export async function DELETE(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}
