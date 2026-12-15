import { NextResponse } from "next/server";
import { getReleaseInfo } from "@/lib/release";

export const dynamic = "force-dynamic";

export async function GET() {
  const release = await getReleaseInfo();
  return NextResponse.json(release, {
    status: 200,
    headers: {
      "Cache-Control": "no-store, max-age=0",
    },
  });
}
