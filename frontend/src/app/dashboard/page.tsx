"use client";
import { ProtectedRoute, AdminRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AdminDashboard } from "@/views/AdminDashboard";
export default function Page() {
  return (
    <ProtectedRoute>
      <AdminRoute>
        <DashboardLayout><AdminDashboard /></DashboardLayout>
      </AdminRoute>
    </ProtectedRoute>
  );
}
