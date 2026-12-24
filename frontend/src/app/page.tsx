"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/context/AuthContext";

export default function HomePage() {
  const { user, isLoading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (isLoading) return;
    if (!user) {
      router.replace("/login");
      return;
    }
    const roleName = user.role?.name || "";
    if (roleName === "ADMIN") router.replace("/dashboard");
    else if (roleName === "DEAN") router.replace("/dean-dashboard");
    else if (roleName === "HOD" || roleName === "PC") router.replace("/hod-dashboard");
    else router.replace("/faculty-portal");
  }, [user, isLoading, router]);

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center font-sans">
      <div className="text-center space-y-4">
        <div className="w-12 h-12 border-3 border-[#2582a1] border-t-transparent rounded-full animate-spin mx-auto" />
        <p className="text-sm font-semibold text-slate-300">The Apollo University Portal Loading...</p>
      </div>
    </div>
  );
}
