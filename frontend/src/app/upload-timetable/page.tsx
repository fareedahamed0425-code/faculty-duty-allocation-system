"use client";

import React, { useState } from "react";
import { Upload, Download, CheckCircle2, AlertTriangle, FileSpreadsheet } from "lucide-react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { ProtectedRoute, AdminRoute } from "@/components/auth/ProtectedRoute";
import apiClient from "@/lib/api";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const PERIODS = [
  { idx: 0, label: "P1 (09:00-10:00)" },
  { idx: 1, label: "P2 (10:00-11:00)" },
  { idx: 2, label: "P3 (11:10-12:10)" },
  { idx: 3, label: "P4 (12:10-13:00)" },
  { idx: 4, label: "P5 (14:00-15:00)" },
  { idx: 5, label: "P6 (15:00-16:00)" },
];

export default function UploadTimetablePage() {
  const [file, setFile] = useState<File | null>(null);
  const [saveToDb, setSaveToDb] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [segResult, setSegResult] = useState<any>(null);
  const [csvPreview, setCsvPreview] = useState<any>(null);
  const [tab, setTab] = useState<"classes" | "faculty" | "labs" | "clashes">("classes");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [selectedLab, setSelectedLab] = useState("");
  const [commitMsg, setCommitMsg] = useState<string | null>(null);

  const isExcel = (name: string) => /\.(xlsx|xls)$/i.test(name);

  const handleUpload = async () => {
    if (!file) return;
    setLoading(true);
    setError(null);
    setCommitMsg(null);
    setSegResult(null);
    setCsvPreview(null);

    try {
      const formData = new FormData();
      formData.append("file", file);

      if (isExcel(file.name)) {
        const res = await apiClient.post(`/timetables/segregate?save_to_db=${saveToDb}`, formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        const data = res.data.results;
        setSegResult(data);
        setSelectedIdx(0);
        const labs = Object.keys(data.lab_schedules || {});
        if (labs.length > 0) setSelectedLab(labs[0]);
        setTab("classes");
      } else {
        const res = await apiClient.post("/timetables/import/preview", formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        setCsvPreview(res.data);
        if (saveToDb && res.data.all_valid_entries?.length > 0) {
          const confirmRes = await apiClient.post("/timetables/import/confirm", {
            version_name: res.data.suggested_version_name || file.name,
            academic_year: res.data.detected_academic_year || "2026-2027",
            semester: res.data.detected_semester || 1,
            activate_immediately: true,
            entries: res.data.all_valid_entries,
          });
          setCommitMsg(confirmRes.data.message || "CSV timetable saved to database!");
        }
      }
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || "Failed to process timetable.");
    } finally {
      setLoading(false);
    }
  };

  const handleCommitAfterPreview = async () => {
    if (!segResult?.all_valid_entries?.length && !csvPreview?.all_valid_entries?.length) return;
    setLoading(true);
    setError(null);
    try {
      const entries = segResult?.all_valid_entries || csvPreview?.all_valid_entries;
      const res = await apiClient.post("/timetables/import/confirm", {
        version_name: csvPreview?.suggested_version_name || `Timetable (${file?.name})`,
        academic_year: "2026-2027",
        semester: 1,
        activate_immediately: true,
        entries,
      });
      setCommitMsg(res.data.message || "Timetable version committed to Neon DB.");
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to commit timetable.");
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadExcel = async () => {
    if (!file || !isExcel(file.name)) return;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await apiClient.post("/timetables/segregate?save_to_db=false&download=true", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        responseType: "blob",
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement("a");
      a.href = url;
      a.download = `segregated_${file.name}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Download failed.");
    }
  };

  const activeClass = segResult?.classes?.[selectedIdx];
  const activeFaculty = segResult?.faculty_roster?.[selectedIdx];
  const labKeys = Object.keys(segResult?.lab_schedules || {});

  return (
    <ProtectedRoute>
      <AdminRoute>
        <DashboardLayout>
          <div className="space-y-6">
        <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-[#0e3b4b]">Master Timetable Upload &amp; Segregation</h2>
              <p className="text-xs text-slate-500">
                Supports multi-sheet Excel workbooks (.xlsx) and flat CSV schedules. Fixed 6-period (P1–P6) grid.
              </p>
            </div>
            {segResult && isExcel(file?.name || "") && (
              <button
                onClick={handleDownloadExcel}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                <Download className="w-4 h-4" /> Download Segregated Excel
              </button>
            )}
          </div>

          <div className="flex flex-col sm:flex-row items-start sm:items-center gap-4">
            <label className="flex items-center gap-2 px-4 py-2.5 rounded-lg border border-dashed border-slate-300 bg-slate-50 hover:bg-slate-100 cursor-pointer text-xs font-medium text-slate-700">
              <FileSpreadsheet className="w-4 h-4 text-[#2582a1]" />
              <span>{file ? file.name : "Choose .xlsx or .csv file"}</span>
              <input
                type="file"
                accept=".xlsx,.xls,.csv"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </label>

            <label className="flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={saveToDb}
                onChange={(e) => setSaveToDb(e.target.checked)}
                className="rounded border-slate-300"
              />
              Sync directly to Neon Database
            </label>

            <button
              onClick={handleUpload}
              disabled={!file || loading}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0e3b4b] hover:bg-[#175166] text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              <Upload className="w-4 h-4" />
              {loading ? "Processing..." : "Parse & Segregate"}
            </button>

            {!saveToDb && (segResult || csvPreview) && (
              <button
                onClick={handleCommitAfterPreview}
                disabled={loading}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" /> Confirm &amp; Save to DB
              </button>
            )}
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {(commitMsg || segResult?.db_sync) && (
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>
                {commitMsg ||
                  `Synced ${segResult.db_sync.entries_count ?? segResult.all_valid_entries?.length ?? 0} entries to active Timetable Version #${segResult.db_sync.version_id}.`}
              </span>
            </div>
          )}
        </div>

        {/* Excel Segregated Preview */}
        {segResult && (
          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
              <div className="flex flex-wrap gap-2">
                {(["classes", "faculty", "labs", "clashes"] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => {
                      setTab(t);
                      setSelectedIdx(0);
                    }}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize cursor-pointer ${
                      tab === t ? "bg-[#0e3b4b] text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {t === "classes" && `Classes (${segResult.classes?.length || 0})`}
                    {t === "faculty" && `Faculty (${segResult.faculty_roster?.length || 0})`}
                    {t === "labs" && `Labs (${labKeys.length})`}
                    {t === "clashes" &&
                      `Clashes (${(segResult.faculty_clashes?.length || 0) + (segResult.lab_clashes?.length || 0)})`}
                  </button>
                ))}
              </div>

              {tab === "classes" && segResult.classes?.length > 0 && (
                <select
                  value={selectedIdx}
                  onChange={(e) => setSelectedIdx(Number(e.target.value))}
                  className="text-xs border border-slate-300 rounded-lg px-3 py-1.5"
                >
                  {segResult.classes.map((c: any, i: number) => (
                    <option key={c.class_name} value={i}>
                      {c.class_name} ({c.department})
                    </option>
                  ))}
                </select>
              )}

              {tab === "faculty" && segResult.faculty_roster?.length > 0 && (
                <select
                  value={selectedIdx}
                  onChange={(e) => setSelectedIdx(Number(e.target.value))}
                  className="text-xs border border-slate-300 rounded-lg px-3 py-1.5"
                >
                  {segResult.faculty_roster.map((f: any, i: number) => (
                    <option key={f.faculty_name} value={i}>
                      {f.faculty_name} ({f.actual_hours} hrs)
                    </option>
                  ))}
                </select>
              )}

              {tab === "labs" && labKeys.length > 0 && (
                <select
                  value={selectedLab}
                  onChange={(e) => setSelectedLab(e.target.value)}
                  className="text-xs border border-slate-300 rounded-lg px-3 py-1.5"
                >
                  {labKeys.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {tab === "classes" && activeClass && <GridTable grid={activeClass.grid} mode="class" />}
            {tab === "faculty" && activeFaculty && <GridTable grid={activeFaculty.schedule} mode="faculty" />}
            {tab === "labs" && selectedLab && <GridTable grid={segResult.lab_schedules[selectedLab]} mode="lab" />}
            {tab === "clashes" && (
              <div className="space-y-2 text-xs">
                {[...(segResult.faculty_clashes || []), ...(segResult.lab_clashes || [])].length === 0 ? (
                  <p className="text-emerald-700 font-medium">No clashes detected!</p>
                ) : (
                  [...(segResult.faculty_clashes || []), ...(segResult.lab_clashes || [])].map((c: any, i: number) => (
                    <div key={i} className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-900">
                      <span className="font-bold">{c.faculty_name || c.lab_name}</span> • {c.day} {c.period}:{" "}
                      {Array.isArray(c.classes) ? c.classes.join(", ") : String(c.classes)}
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}

        {/* CSV Preview */}
        {csvPreview && (
          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
            <h3 className="text-sm font-bold text-slate-800">
              CSV Preview ({csvPreview.valid_rows_count} valid / {csvPreview.total_rows} total)
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left border-collapse">
                <thead>
                  <tr className="bg-slate-100 text-slate-600">
                    <th className="p-2 border">Day</th>
                    <th className="p-2 border">Time</th>
                    <th className="p-2 border">Class</th>
                    <th className="p-2 border">Subject</th>
                    <th className="p-2 border">Faculty</th>
                    <th className="p-2 border">Room</th>
                  </tr>
                </thead>
                <tbody>
                  {(csvPreview.preview_entries || []).map((r: any, idx: number) => (
                    <tr key={idx} className="border-t">
                      <td className="p-2 border">{DAYS[r.day_of_week] || r.day_name}</td>
                      <td className="p-2 border">{r.start_time}-{r.end_time}</td>
                      <td className="p-2 border font-semibold">{r.class_name}</td>
                      <td className="p-2 border">{r.subject_name}</td>
                      <td className="p-2 border">{r.faculty_name}</td>
                      <td className="p-2 border">{r.room_number}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
        </DashboardLayout>
      </AdminRoute>
    </ProtectedRoute>
  );
}

function GridTable({ grid, mode }: { grid: Record<string, any>; mode: "class" | "faculty" | "lab" }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs border-collapse">
        <thead>
          <tr className="bg-[#0e3b4b] text-white">
            <th className="p-2.5 border border-slate-300 text-left">Day</th>
            {PERIODS.map((p) => (
              <th key={p.idx} className="p-2.5 border border-slate-300 text-left">
                {p.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {DAYS.map((day) => {
            const row = grid?.[day] || {};
            return (
              <tr key={day} className="hover:bg-slate-50">
                <td className="p-2.5 border border-slate-200 font-bold text-slate-700">{day}</td>
                {PERIODS.map((p) => {
                  const raw = row[p.idx] ?? row[String(p.idx)];
                  const cell = Array.isArray(raw) ? raw[0] : raw;
                  return (
                    <td key={p.idx} className="p-2 border border-slate-200 align-top min-w-[130px]">
                      {cell ? (
                        <div className="space-y-0.5">
                          <p className="font-semibold text-[#0e3b4b]">
                            {mode === "class"
                              ? cell.subject_code || cell.subject
                              : `${cell.class_name || ""} • ${cell.subject_code || cell.subject || ""}`}
                          </p>
                          <p className="text-[11px] text-slate-500">
                            {mode === "class" ? cell.faculty_name : cell.room_number || ""}
                          </p>
                        </div>
                      ) : (
                        <span className="text-slate-300">—</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
