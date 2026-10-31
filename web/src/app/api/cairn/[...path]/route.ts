import { NextRequest, NextResponse } from "next/server";

const UPSTREAM = process.env.CAIRN_SERVER_URL ?? "http://127.0.0.1:8000";

async function proxy(
  request: NextRequest,
  ctx: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await ctx.params;
  const search = new URL(request.url).search;
  const target = `${UPSTREAM}/${path.map(encodeURIComponent).join("/")}${search}`;

  const method = request.method;
  const requestContentType = request.headers.get("content-type") ?? "application/json";
  const init: RequestInit = {
    method,
    headers: { "content-type": requestContentType },
    cache: "no-store",
  };
  if (method !== "GET" && method !== "HEAD") {
    if (requestContentType.includes("multipart/form-data")) {
      // Binary uploads (challenge attachments) must pass through byte-exact:
      // text() would re-encode the body as UTF-8 and corrupt it. The original
      // content-type carries the multipart boundary, so keep it verbatim.
      init.body = await request.arrayBuffer();
    } else {
      init.body = await request.text();
    }
  }

  try {
    const upstream = await fetch(target, init);
    const contentType = upstream.headers.get("content-type") ?? "application/json";
    // SSE（/events/stream）必须原样转发字节流：text()/arrayBuffer() 会把整条
    // 事件流缓冲到连接关闭，EventSource 就收不到任何增量了。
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
    // Binary payloads (e.g. writeup.docx) must bypass text decoding — reading
    // them as UTF-8 text corrupts the bytes. Detect positively: an attachment
    // disposition marks a download. (Content-type sniffing is unreliable here —
    // the docx MIME contains "xml", which looks textual at a glance.)
    const disposition = upstream.headers.get("content-disposition");
    const isBinary = Boolean(disposition?.startsWith("attachment"));
    const body = isBinary ? await upstream.arrayBuffer() : await upstream.text();
    const headers: Record<string, string> = {
      "content-type": contentType,
      "cache-control": "no-store",
    };
    if (disposition) headers["content-disposition"] = disposition;
    return new NextResponse(body, {
      status: upstream.status,
      headers,
    });
  } catch {
    return NextResponse.json(
      { detail: `cairn server unreachable at ${UPSTREAM}` },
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
