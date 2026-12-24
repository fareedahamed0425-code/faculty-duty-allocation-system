"use client";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AIAssistantPage } from "@/views/AIAssistantPage";
export default function Page() {
  return <ProtectedRoute><DashboardLayout><AIAssistantPage /></DashboardLayout></ProtectedRoute>;
}
