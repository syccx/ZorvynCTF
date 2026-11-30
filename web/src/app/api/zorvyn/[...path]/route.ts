import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const UPSTREAM = process.env.ZORVYN_SERVER_URL ?? "http://127.0.0.1:8000";
const DEFAULT_TIMEOUT_MS = 180_000;

function isStreamingPath(segments: string[]): boolean {
  const joined = segments.join("/");
  return joined === "events/stream" || joined.endsWith("/ask/stream");
}

async function proxy(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await ctx.params;
  const search = new URL(request.url).search;
  const target = `${UPSTREAM}/${path.map(encodeURIComponent).join("/")}${search}`;

  const method = request.method;
  const headers: Record<string, string> = {};
  const requestContentType = request.headers.get("content-type");
  if (requestContentType) {
    headers["content-type"] = requestContentType;
  } else if (method !== "GET" && method !== "HEAD") {
    headers["content-type"] = "application/json";
  }
  const requestContentLength = request.headers.get("content-length");
  if (requestContentLength) {
    headers["content-length"] = requestContentLength;
  }
  const authHeader = request.headers.get("authorization");
  if (authHeader) {
    headers["authorization"] = authHeader;
  }
  const tokenHeader = request.headers.get("x-zorvyn-token");
  if (tokenHeader) {
    headers["x-zorvyn-token"] = tokenHeader;
  }
  const cookieHeader = request.headers.get("cookie");
  if (cookieHeader) {
    headers["cookie"] = cookieHeader;
  }

  const streaming = isStreamingPath(path);
  const signal = streaming
    ? request.signal
    : AbortSignal.any([request.signal, AbortSignal.timeout(DEFAULT_TIMEOUT_MS)]);

  const init: RequestInit & { duplex?: "half" } = {
    method,
    headers,
    cache: "no-store",
    signal,
  };
  if (method !== "GET" && method !== "HEAD" && request.body !== null) {
    // 直接透传请求体字节流，避免大附件（<=200MB）整包进 Node.js 堆内存。
    init.body = request.body;
    init.duplex = "half";
  }

  try {
    const upstream = await fetch(target, init);
    const contentType = upstream.headers.get("content-type") ?? "application/json";
    // SSE（/events/stream、/ask/stream）原样转发无缓冲流，同时随 request.signal 断连回收。
    if (contentType.includes("text/event-stream")) {
      return new NextResponse(upstream.body, {
        status: upstream.status,
        headers: {
          "content-type": "text/event-stream",
          "cache-control": "no-cache, no-transform",
          "x-accel-buffering": "no",
        },
      });
    }
    const responseHeaders: Record<string, string> = {
      "content-type": contentType,
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    };
    const disposition = upstream.headers.get("content-disposition");
    if (disposition) responseHeaders["content-disposition"] = disposition;
    const contentLength = upstream.headers.get("content-length");
    if (contentLength) responseHeaders["content-length"] = contentLength;

    // 204/304 等无响应体状态不能附带 body，其余统一流式透传（保留图片/DOCX/ZIP 原始字节）。
    const hasBody = upstream.status !== 204 && upstream.status !== 205 && upstream.status !== 304;
    const response = new NextResponse(hasBody ? upstream.body : null, {
      status: upstream.status,
      headers: responseHeaders,
    });
    const setCookies = upstream.headers.getSetCookie?.() ?? [];
    for (const cookie of setCookies) {
      response.headers.append("set-cookie", cookie);
    }
    return response;
  } catch (err) {
    if (request.signal.aborted) {
      return new NextResponse(null, { status: 499 });
    }
    if (err instanceof Error && err.name === "TimeoutError") {
      console.error(`[zorvyn-bff] upstream timeout: ${method} ${target}`);
      return NextResponse.json(
        { detail: `zorvyn server timed out after ${DEFAULT_TIMEOUT_MS / 1000}s` },
        { status: 504 }
      );
    }
    console.error(`[zorvyn-bff] upstream error: ${method} ${target}`, err);
    return NextResponse.json(
      { detail: `zorvyn server unreachable at ${UPSTREAM}` },
      { status: 502 }
    );
  }
}

export {
  proxy as GET,
  proxy as POST,
  proxy as PUT,
  proxy as DELETE,
  proxy as PATCH,
};
