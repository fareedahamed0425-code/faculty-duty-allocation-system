"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { FacultyManagement } from "@/views/FacultyManagement";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><FacultyManagement /></DashboardLayout></ProtectedRoute>;
}
