import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "DevMind - Understand. Investigate. Improve.", template: "%s - DevMind" },
  description: "Repository intelligence for developers: index a GitHub repository, search code semantically, chat with citations, and investigate issues with evidence-backed reports.",
  icons: { icon: "/icon.svg" },
};
export const viewport: Viewport = { themeColor: "#0d0e12", colorScheme: "dark" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body>{children}</body>
    </html>
  );
}
