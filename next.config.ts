import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  async rewrites() {
    const origin = process.env.FRAMEFLUX_API_ORIGIN ?? "http://127.0.0.1:8123";
    return [
      { source: "/vision/:path*", destination: `${origin}/:path*` },
      { source: "/api/v1/:path*", destination: `${origin}/api/v1/:path*` },
    ];
  },
  /* config options here */
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
