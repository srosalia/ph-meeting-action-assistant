import { NextResponse } from "next/server";
import { MeetingBundle, runBridge, spawnBackgroundWorker } from "@/lib/backend";

export const runtime = "nodejs";

export async function POST(request: Request, context: { params: { id: string } }) {
  try {
    const command = new URL(request.url).searchParams.get("action") === "reprocess" ? "reprocess" : "retry";
    const bundle = await runBridge<MeetingBundle | { error: string }>([command, "--meeting-id", context.params.id]);
    if ("error" in bundle) return NextResponse.json(bundle, { status: 409 });
    spawnBackgroundWorker(bundle.meeting);
    return NextResponse.json(bundle, { status: 202 });
  } catch {
    return NextResponse.json({ error: "Meeting not found" }, { status: 404 });
  }
}
