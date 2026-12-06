import type { NextConfig } from "next";

const backendApiUrl = (process.env.BACKEND_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

const nextConfig: NextConfig = {
  allowedDevOrigins: ["127.0.0.1", "localhost", "192.168.1.39", "viewer-alto-nerve-mentor.trycloudflare.com", "*.trycloudflare.com"],
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendApiUrl}/:path*` }];
  },
};

export default nextConfig;
