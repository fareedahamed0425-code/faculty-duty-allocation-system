"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { FacultyPortal } from "@/views/FacultyPortal";
export default function Page() {
  return (
    <ProtectedRoute>
      <DashboardLayout><FacultyPortal /></DashboardLayout>
    </ProtectedRoute>
  );
}
