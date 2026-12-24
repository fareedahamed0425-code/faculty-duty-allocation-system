"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AuditLogsPage } from "@/views/AuditLogsPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><AuditLogsPage /></DashboardLayout></ProtectedRoute>;
}
