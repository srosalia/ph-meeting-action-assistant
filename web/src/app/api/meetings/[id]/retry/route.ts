import { NextResponse } from "next/server";
import { MeetingBundle, runBridge, spawnBackgroundWorker } from "@/lib/backend";

export const runtime = "nodejs";

export async function POST(_req: Request, context: { params: { id: string } }) {
  try {
    const bundle = await runBridge<MeetingBundle>(["retry", "--meeting-id", context.params.id]);
    spawnBackgroundWorker(bundle.meeting.id);
    return NextResponse.json(bundle, { status: 202 });
  } catch {
    return NextResponse.json({ error: "Meeting not found" }, { status: 404 });
  }
}
