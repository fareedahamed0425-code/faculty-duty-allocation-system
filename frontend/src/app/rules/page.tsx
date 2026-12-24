"use client";
import { ProtectedRoute, AdminRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { SystemRulesPage } from "@/views/SystemRulesPage";
export default function Page() {
  return <ProtectedRoute><AdminRoute><DashboardLayout><SystemRulesPage /></DashboardLayout></AdminRoute></ProtectedRoute>;
}
