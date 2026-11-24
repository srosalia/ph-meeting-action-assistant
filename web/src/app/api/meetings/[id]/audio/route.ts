import { createReadStream, statSync } from "fs";
import { Readable } from "stream";
import { NextResponse } from "next/server";
import { MeetingBundle, runBridge } from "@/lib/backend";

export const runtime = "nodejs";

export async function GET(request: Request, context: { params: { id: string } }) {
  try {
    const bundle = await runBridge<MeetingBundle>(["get", "--meeting-id", context.params.id]);
    const filePath = bundle.meeting.storage_path;
    const stat = statSync(filePath);
    const fileSize = stat.size;
    const contentType = filePath.endsWith(".wav")
      ? "audio/wav"
      : filePath.endsWith(".m4a")
      ? "audio/mp4"
      : "audio/mpeg";

    const range = request.headers.get("range");
    if (range) {
      const [startStr, endStr] = range.replace(/bytes=/, "").split("-");
      const start = parseInt(startStr, 10);
      const end = endStr ? parseInt(endStr, 10) : fileSize - 1;
      const chunkSize = end - start + 1;
      const stream = createReadStream(filePath, { start, end });
      return new NextResponse(Readable.toWeb(stream) as ReadableStream, {
        status: 206,
        headers: {
          "Content-Range": `bytes ${start}-${end}/${fileSize}`,
          "Accept-Ranges": "bytes",
          "Content-Length": String(chunkSize),
          "Content-Type": contentType,
        },
      });
    }

    const stream = createReadStream(filePath);
    return new NextResponse(Readable.toWeb(stream) as ReadableStream, {
      status: 200,
      headers: {
        "Content-Length": String(fileSize),
        "Accept-Ranges": "bytes",
        "Content-Type": contentType,
      },
    });
  } catch {
    return NextResponse.json({ error: "Audio not found" }, { status: 404 });
  }
}
