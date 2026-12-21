import type { Metadata } from "next";
import { headers } from "next/headers";
import "./globals.css";

export async function generateMetadata(): Promise<Metadata> {
  const requestHeaders = await headers();
  const host = requestHeaders.get("x-forwarded-host") ?? requestHeaders.get("host") ?? "localhost:3000";
  const protocol = requestHeaders.get("x-forwarded-proto") ?? (host.startsWith("localhost") ? "http" : "https");
  const base = new URL(`${protocol}://${host}`);
  const image = new URL("/og.png", base).toString();
  return {
    metadataBase: base,
    title: "Atlas · Agentic Project Manager",
    description: "See how agents trace project changes, propose a revised plan and wait for a manager to approve it.",
    openGraph: {
      title: "Atlas",
      description: "A project plan that adapts to change without removing the manager from the decision.",
      images: [{ url: image, width: 1200, height: 630, alt: "Atlas agentic project manager control room" }],
    },
    twitter: { card: "summary_large_image", title: "Atlas", images: [image] },
  };
}

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
