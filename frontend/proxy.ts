import { NextResponse, type NextRequest } from "next/server";

// This is an early navigation check only. The API remains responsible for
// validating the session and enforcing permissions on every data request.
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  // Public, data-free shell only. Device drafts are account-scoped; preparing
  // and syncing still require the API's current authentication and permissions.
  if (pathname === "/counts/offline" || pathname === "/recipes") return NextResponse.next();
  if (pathname === "/login") {
    // Older cached forms used GET. Never propagate credential query strings.
    if (request.nextUrl.searchParams.has("password") || request.nextUrl.searchParams.has("email")) {
      const response = NextResponse.redirect(new URL("/login", request.url));
      response.headers.set("Cache-Control", "private, no-store");
      return response;
    }
    const response = NextResponse.next();
    response.headers.set("Cache-Control", "private, no-store");
    return response;
  }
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
  matcher: ["/((?!api(?:/|$)|_next(?:/|$)|.*\\.[^/]+$).*)"],
};
