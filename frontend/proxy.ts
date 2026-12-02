import { NextResponse, type NextRequest } from "next/server";

// This is an early navigation check only. The API remains responsible for
// validating the session and enforcing permissions on every data request.
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (pathname === "/" || request.cookies.get("inventory_session")?.value) {
    return NextResponse.next();
  }
  const login = new URL("/login", request.url);
  login.searchParams.set("next", `${pathname}${search}`);
  const response = NextResponse.redirect(login);
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}

export const config = {
  // Leave login, API responses and static assets accessible without a session.
  matcher: ["/((?!api(?:/|$)|_next(?:/|$)|login(?:/|$)|.*\\.[^/]+$).*)"],
};
