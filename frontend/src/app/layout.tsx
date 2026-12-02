import type { Metadata } from "next";
import { Big_Shoulders_Display, Hanken_Grotesk } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/components/AuthProvider";
import BuddyHost from "@/components/Buddy";

const sans = Hanken_Grotesk({ subsets: ["latin"], variable: "--font-sans", display: "swap" });
const display = Big_Shoulders_Display({ subsets: ["latin"], weight: ["600", "700", "800", "900"], variable: "--font-display", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Syllabus Planner", template: "%s | Syllabus Planner" },
  description: "Upload a syllabus and every exam, quiz and assignment lands on your calendar.",
  applicationName: "Syllabus Planner",
  openGraph: {
    title: "Syllabus Planner",
    description: "Upload a syllabus and every exam, quiz and assignment lands on your calendar.",
    type: "website",
  },
};

export const viewport = { themeColor: "#18203A" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${display.variable}`}>
      <body>
        <AuthProvider>
          {children}
          <BuddyHost />
        </AuthProvider>
      </body>
    </html>
  );
}
