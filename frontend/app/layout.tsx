import "./globals.css";
import type { ReactNode } from "react";

export const metadata = {
  title: "Job Assistant",
  description: "Truthful resume matching and tailoring",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
