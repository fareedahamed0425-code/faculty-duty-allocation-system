"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { SubstitutionsPage } from "@/views/SubstitutionsPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><SubstitutionsPage /></DashboardLayout></ProtectedRoute>;
}
