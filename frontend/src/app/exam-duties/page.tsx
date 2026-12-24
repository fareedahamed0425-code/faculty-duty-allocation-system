"use client";

import React, { useEffect, useState } from "react";
import { ClipboardCheck, Plus, Upload, Download, Trash2, Check, AlertTriangle } from "lucide-react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { useAuth } from "@/context/AuthContext";
import apiClient from "@/lib/api";
import { ExamDuty as ExamDutyItem } from "@/types";

export default function ExamDutiesPage() {
  const { user } = useAuth();
  const isAdmin = user?.role?.name?.toUpperCase() === "ADMIN";

  const [duties, setDuties] = useState<ExamDutyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  // Dynamic Allocation form state
  const [examName, setExamName] = useState("Mid-Term Examination 2026");
  const [courseCode, setCourseCode] = useState("CS101");
  const [courseName, setCourseName] = useState("Programming for Problem Solving");
  const [date, setDate] = useState("2026-09-22");
  const [reportingTime, setReportingTime] = useState("08:30 AM");
  const [startTime, setStartTime] = useState("09:00 AM");
  const [endTime, setEndTime] = useState("12:00 PM");
  const [venue, setVenue] = useState("Exam Hall B-204");
  const [requiredCount, setRequiredCount] = useState(2);

  // Bulk import state
  const [importFile, setImportFile] = useState<File | null>(null);
  const [previewData, setPreviewData] = useState<any>(null);

  const fetchDuties = async () => {
    try {
      const res = await apiClient.get<ExamDutyItem[]>("/exam-duties");
      setDuties(res.data || []);
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to load exam duties.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDuties();
  }, []);

  const handleDynamicAllocate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      const res = await apiClient.post("/exam-duties/dynamic-allocate", {
        exam_name: examName,
        course_code: courseCode,
        course_name: courseName,
        date,
        reporting_time: reportingTime,
        exam_start_time: startTime,
        exam_end_time: endTime,
        venue,
        required_count: Number(requiredCount),
        role_type: "Room Invigilator",
        strict_timetable_check: true,
        target_roles: ["FACULTY", "ADDITIONAL_MEMBERS"],
      });
      setMsg(res.data.summary_message || "Exam duties allocated.");
      await fetchDuties();
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Dynamic allocation failed.");
    }
  };

  const handleDownloadTemplate = async () => {
    const res = await apiClient.get("/exam-duties/template/csv", { responseType: "blob" });
    const url = window.URL.createObjectURL(new Blob([res.data]));
    const a = document.createElement("a");
    a.href = url;
    a.download = "exam_timetable_template.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handlePreviewImport = async () => {
    if (!importFile) return;
    setError(null);
    setMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", importFile);
      const res = await apiClient.post("/exam-duties/import/preview", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setPreviewData(res.data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to preview exam timetable.");
    }
  };

  const handleConfirmImport = async () => {
    if (!previewData?.all_valid_entries) return;
    setError(null);
    try {
      const res = await apiClient.post("/exam-duties/import/confirm", {
        entries: previewData.all_valid_entries,
      });
      setMsg(res.data.message);
      setPreviewData(null);
      setImportFile(null);
      await fetchDuties();
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to confirm exam duty import.");
    }
  };

  const handleAcknowledge = async (id: number) => {
    try {
      await apiClient.patch(`/exam-duties/${id}/acknowledge`);
      await fetchDuties();
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to acknowledge duty.");
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await apiClient.delete(`/exam-duties/${id}`);
      await fetchDuties();
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to cancel duty.");
    }
  };

  return (
    <ProtectedRoute>
      <DashboardLayout>
        <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-bold text-[#0e3b4b] flex items-center gap-2">
              <ClipboardCheck className="w-5 h-5 text-[#2582a1]" /> Exam Invigilation Duties
            </h2>
            <p className="text-xs text-slate-500">
              Conflict-checked, exemption-aware exam duty allocation and faculty acknowledgement.
            </p>
          </div>
          {isAdmin && (
            <button
              onClick={handleDownloadTemplate}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" /> Exam CSV Template
            </button>
          )}
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" /> {error}
          </div>
        )}
        {msg && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800">
            {msg}
          </div>
        )}

        {isAdmin && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Dynamic Single-Slot Allocator */}
            <form onSubmit={handleDynamicAllocate} className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-800 flex items-center gap-1.5">
                <Plus className="w-4 h-4 text-[#2582a1]" /> Dynamic Invigilator Allocator
              </h3>
              <div className="grid grid-cols-2 gap-2.5 text-xs">
                <input value={examName} onChange={(e) => setExamName(e.target.value)} placeholder="Exam Name" className="border rounded-lg p-2 col-span-2" required />
                <input value={courseCode} onChange={(e) => setCourseCode(e.target.value)} placeholder="Course Code" className="border rounded-lg p-2" required />
                <input value={courseName} onChange={(e) => setCourseName(e.target.value)} placeholder="Course Name" className="border rounded-lg p-2" required />
                <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="border rounded-lg p-2" required />
                <input value={venue} onChange={(e) => setVenue(e.target.value)} placeholder="Venue / Hall" className="border rounded-lg p-2" required />
                <input value={reportingTime} onChange={(e) => setReportingTime(e.target.value)} placeholder="Reporting Time" className="border rounded-lg p-2" required />
                <input type="number" min={1} max={20} value={requiredCount} onChange={(e) => setRequiredCount(Number(e.target.value))} placeholder="Invigilators" className="border rounded-lg p-2" required />
                <input value={startTime} onChange={(e) => setStartTime(e.target.value)} placeholder="Start Time" className="border rounded-lg p-2" required />
                <input value={endTime} onChange={(e) => setEndTime(e.target.value)} placeholder="End Time" className="border rounded-lg p-2" required />
              </div>
              <button type="submit" className="px-4 py-2 rounded-lg bg-[#0e3b4b] hover:bg-[#175166] text-white text-xs font-semibold cursor-pointer">
                Auto-Allocate Invigilators
              </button>
            </form>

            {/* Bulk Exam Timetable Import */}
            <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
              <h3 className="text-sm font-bold text-slate-800 flex items-center gap-1.5">
                <Upload className="w-4 h-4 text-[#2582a1]" /> Bulk Exam Schedule Import
              </h3>
              <p className="text-xs text-slate-500">
                Upload an exam timetable CSV/XLSX to preview slots and auto-assign conflict-free invigilators.
              </p>
              <div className="flex items-center gap-3">
                <input
                  type="file"
                  accept=".csv,.xlsx,.xls"
                  onChange={(e) => setImportFile(e.target.files?.[0] || null)}
                  className="text-xs"
                />
                <button
                  onClick={handlePreviewImport}
                  disabled={!importFile}
                  className="px-3.5 py-2 rounded-lg bg-[#2582a1] text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  Preview Import
                </button>
              </div>
              {previewData && (
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-2 text-xs">
                  <p className="font-semibold">
                    Parsed {previewData.valid_rows_count} valid slots ({previewData.error_count} errors).
                  </p>
                  <button
                    onClick={handleConfirmImport}
                    className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-semibold cursor-pointer"
                  >
                    Confirm &amp; Dispatch All Duties
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Exam Duties Table */}
        <div className="bg-white border border-slate-200 rounded-xl p-5 overflow-x-auto">
          <h3 className="text-sm font-bold text-slate-800 mb-3">Scheduled Exam Duties ({duties.length})</h3>
          {loading ? (
            <p className="text-xs text-slate-500 py-6 text-center">Loading exam duties...</p>
          ) : duties.length === 0 ? (
            <p className="text-xs text-slate-500 py-6 text-center">No exam duties scheduled yet.</p>
          ) : (
            <table className="w-full text-xs text-left border-collapse">
              <thead>
                <tr className="bg-slate-100 text-slate-600">
                  <th className="p-2.5 border">Date</th>
                  <th className="p-2.5 border">Exam &amp; Course</th>
                  <th className="p-2.5 border">Time &amp; Venue</th>
                  <th className="p-2.5 border">Assigned Faculty</th>
                  <th className="p-2.5 border">Status</th>
                  <th className="p-2.5 border">Actions</th>
                </tr>
              </thead>
              <tbody>
                {duties.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50">
                    <td className="p-2.5 border font-medium">{d.date}</td>
                    <td className="p-2.5 border">
                      <p className="font-semibold text-slate-800">{d.exam_name}</p>
                      <p className="text-[11px] text-slate-500">{d.course_code} • {d.course_name}</p>
                    </td>
                    <td className="p-2.5 border">
                      <p>{d.exam_start_time} - {d.exam_end_time}</p>
                      <p className="text-[11px] text-slate-500">Report: {d.reporting_time} • {d.venue}</p>
                    </td>
                    <td className="p-2.5 border">
                      <p className="font-semibold">{d.assigned_faculty_name}</p>
                      <p className="text-[11px] text-slate-500">{d.assigned_faculty_code} • {d.role_type}</p>
                    </td>
                    <td className="p-2.5 border">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                          d.status === "ACKNOWLEDGED" ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {d.status}
                      </span>
                    </td>
                    <td className="p-2.5 border">
                      <div className="flex items-center gap-2">
                        {d.status !== "ACKNOWLEDGED" && (
                          <button
                            onClick={() => handleAcknowledge(d.id)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-600 text-white text-[11px] cursor-pointer"
                          >
                            <Check className="w-3 h-3" /> Ack
                          </button>
                        )}
                        {isAdmin && (
                          <button
                            onClick={() => handleDelete(d.id)}
                            className="p-1 rounded text-red-600 hover:bg-red-50 cursor-pointer"
                            title="Cancel Duty"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      </DashboardLayout>
    </ProtectedRoute>
  );
}
