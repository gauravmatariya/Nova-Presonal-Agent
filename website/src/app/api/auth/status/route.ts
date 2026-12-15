import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

export async function GET() {
  const supabaseUrl = Boolean(process.env.NEXT_PUBLIC_SUPABASE_URL?.trim());
  const supabaseAnonKey = Boolean(process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim());
  const configured = supabaseUrl && supabaseAnonKey;

  return NextResponse.json(
    {
      configured,
      mode: configured ? "supabase-preview" : "local-desktop-only",
      missingKeys: [
        ...(!supabaseUrl ? ["NEXT_PUBLIC_SUPABASE_URL"] : []),
        ...(!supabaseAnonKey ? ["NEXT_PUBLIC_SUPABASE_ANON_KEY"] : []),
      ],
    },
    {
      status: 200,
      headers: {
        "Cache-Control": "no-store, max-age=0",
      },
    }
  );
}
