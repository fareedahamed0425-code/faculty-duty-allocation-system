"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AcademicCalendarPage } from "@/views/AcademicCalendarPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><AcademicCalendarPage /></DashboardLayout></ProtectedRoute>;
}
