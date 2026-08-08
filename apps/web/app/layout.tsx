import type { Metadata, Viewport } from "next";

import { AuthProvider } from "@/features/auth/AuthProvider";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Tesseract Social Intelligence",
    template: "%s · Tesseract SI",
  },
  description:
    "Internal audience intelligence for Tesseract Esports broadcasts — collection, live monitoring, analytics and AI summaries.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#111721",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-plane font-sans text-ink antialiased">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
