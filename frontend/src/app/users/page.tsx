"use client";
import { ProtectedRoute, AdminRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { UserManagement } from "@/views/UserManagement";
export default function Page() {
  return <ProtectedRoute><AdminRoute><DashboardLayout><UserManagement /></DashboardLayout></AdminRoute></ProtectedRoute>;
}
