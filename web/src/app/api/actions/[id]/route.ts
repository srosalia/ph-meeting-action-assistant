import { NextResponse } from "next/server";
import { runBridge } from "@/lib/backend";

export const runtime = "nodejs";

export async function PATCH(request: Request, context: { params: { id: string } }) {
  try {
    const body = await request.json();
    const status = String(body.review_status || "");
    if (!["unreviewed", "confirmed", "dismissed"].includes(status)) {
      return NextResponse.json({ error: "Invalid review_status" }, { status: 400 });
    }
    const res = await runBridge<{ action_id: string; review_status: string }>([
      "review-action",
      "--action-id", context.params.id,
      "--status", status,
    ]);
    return NextResponse.json(res);
  } catch {
    return NextResponse.json({ error: "Action item not found" }, { status: 404 });
  }
}
