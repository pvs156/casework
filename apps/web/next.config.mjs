// Public demo build (NEXT_PUBLIC_REPLAY_ONLY=1): there is no API, so every page leads to the recorded replay.
const replayOnly = process.env.NEXT_PUBLIC_REPLAY_ONLY === "1";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async redirects() {
    return replayOnly
      ? ["/", "/cases/:path*"].map((source) => ({ source, destination: "/replay", permanent: false }))
      : [];
  },
};
export default nextConfig;
