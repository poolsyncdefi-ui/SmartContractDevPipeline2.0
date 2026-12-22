/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Le dashboard parle a l'API FastAPI (port 8000 par defaut)
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000",
  },
};

module.exports = nextConfig;