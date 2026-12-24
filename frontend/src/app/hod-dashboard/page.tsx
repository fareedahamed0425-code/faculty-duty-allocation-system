"use client";
import { ProtectedRoute, RoleRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { HODDashboard } from "@/views/HODDashboard";
export default function Page() {
  return (
    <ProtectedRoute>
      <RoleRoute allowedRoles={["ADMIN", "HOD", "PC"]}>
        <DashboardLayout><HODDashboard /></DashboardLayout>
      </RoleRoute>
    </ProtectedRoute>
  );
}
