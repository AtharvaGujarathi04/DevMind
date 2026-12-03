import { NextResponse, type NextRequest } from "next/server";

// Cheap edge guard: unauthenticated visitors never see app shells. Real authorization is enforced by the API.
const PROTECTED = ["/dashboard", "/repositories", "/settings"];

export function middleware(req: NextRequest) {
  const path = req.nextUrl.pathname;
  const hasSession = req.cookies.has("devmind_session");
  if (PROTECTED.some((p) => path === p || path.startsWith(`${p}/`)) && !hasSession) {
    const url = req.nextUrl.clone();
    url.pathname = "/login";
    url.searchParams.set("next", path);
    return NextResponse.redirect(url);
  }
  if ((path === "/login" || path === "/signup") && hasSession) {
    const url = req.nextUrl.clone();
    url.pathname = "/dashboard";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/dashboard/:path*", "/repositories/:path*", "/settings/:path*", "/login", "/signup"] };
