"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AbsencesPage } from "@/views/AbsencesPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><AbsencesPage /></DashboardLayout></ProtectedRoute>;
}
