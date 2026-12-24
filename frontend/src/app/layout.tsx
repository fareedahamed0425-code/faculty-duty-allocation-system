import type { Metadata } from "next";
import "../index.css";
import { AuthProvider } from "@/context/AuthContext";

export const metadata: Metadata = {
  title: "The Apollo University — Faculty Substitution & Duty Allocation System",
  description: "Timetable segregation, faculty substitution allocation, and exam duty management.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#f8fafc] text-slate-900 antialiased">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
