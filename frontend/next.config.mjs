/** @type {import('next').NextConfig} */
const nextConfig = {
  async headers() {
    return [{ source: "/:worker(count-offline-sw|recipe-offline-sw).js", headers: [{ key: "Cache-Control", value: "no-store, must-revalidate" }] }];
  },
  output: "standalone",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.INTERNAL_API_URL || "http://localhost:8000"}/api/:path*` }];
  },
};
export default nextConfig;
