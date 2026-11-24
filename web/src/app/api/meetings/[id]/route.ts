import { NextResponse } from "next/server";
import { MeetingBundle, runBridge } from "@/lib/backend";

export const runtime = "nodejs";

export async function GET(_req: Request, context: { params: { id: string } }) {
  try {
    const bundle = await runBridge<MeetingBundle>(["get", "--meeting-id", context.params.id]);
    return NextResponse.json(bundle);
  } catch {
    return NextResponse.json({ error: "Meeting not found" }, { status: 404 });
  }
}
