"use client";
import { ProtectedRoute, RoleRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { DeanDashboard } from "@/views/DeanDashboard";
export default function Page() {
  return (
    <ProtectedRoute>
      <RoleRoute allowedRoles={["ADMIN", "DEAN"]}>
        <DashboardLayout><DeanDashboard /></DashboardLayout>
      </RoleRoute>
    </ProtectedRoute>
  );
}
