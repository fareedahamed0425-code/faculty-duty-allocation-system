"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { TimetablePage } from "@/views/TimetablePage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><TimetablePage /></DashboardLayout></ProtectedRoute>;
}
