import { mkdir, writeFile } from "fs/promises";
import path from "path";
import crypto from "crypto";
import { NextResponse } from "next/server";
import { MeetingBundle, MeetingRecord, runBridge, spawnBackgroundWorker, UPLOADS_DIR } from "@/lib/backend";

export const runtime = "nodejs";

export async function GET() {
  try {
    const data = await runBridge<{ meetings: MeetingRecord[] }>(["list"]);
    return NextResponse.json(data);
  } catch (err) {
    return NextResponse.json({ error: String(err) }, { status: 500 });
  }
}

export async function POST(request: Request) {
  try {
    const formData = await request.formData();
    const file = formData.get("file");
    if (!file || typeof file === "string" || typeof file.arrayBuffer !== "function") {
      return NextResponse.json({ error: "Missing audio file field 'file'." }, { status: 400 });
    }
    const origName = "name" in file && typeof file.name === "string" ? file.name : "upload.mp3";
    const title = String(formData.get("title") || origName).trim();
    const offsetRaw = String(formData.get("original_offset_sec") || "0").trim();
    const offsetSec = Number.isFinite(Number(offsetRaw)) && Number(offsetRaw) >= 0 ? Number(offsetRaw) : 0;

    await mkdir(UPLOADS_DIR, { recursive: true });
    const safeName = origName.replace(/[^a-zA-Z0-9._-]/g, "_");
    const uniqueName = `${crypto.randomUUID()}_${safeName}`;
    const targetPath = path.join(UPLOADS_DIR, uniqueName);
    const bytes = Buffer.from(await file.arrayBuffer());
    await writeFile(targetPath, bytes);

    const bundle = await runBridge<MeetingBundle>([
      "create",
      "--title", title,
      "--audio-filename", origName,
      "--storage-path", targetPath,
      "--original-offset-sec", String(offsetSec),
    ]);

    spawnBackgroundWorker(bundle.meeting.id);
    return NextResponse.json(bundle, { status: 202 });
  } catch (err) {
    return NextResponse.json({ error: String(err) }, { status: 500 });
  }
}
