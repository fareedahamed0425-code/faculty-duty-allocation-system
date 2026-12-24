"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { ReportsPage } from "@/views/ReportsPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><ReportsPage /></DashboardLayout></ProtectedRoute>;
}
