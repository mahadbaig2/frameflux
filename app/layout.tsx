import type { Metadata } from "next";
import { AuthGate } from "@/components/auth/AuthGate";
import "./globals.css";

export const metadata: Metadata = {
  title: "FrameFlux | Real-Time Video Intelligence",
  description:
    "Open-source real-time video intelligence and continuous machine perception platform.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#090C10] text-[#F0F4F8] antialiased">
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
