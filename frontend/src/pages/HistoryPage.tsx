import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  Coins,
  Hash,
  History as HistoryIcon,
  Loader2,
  RefreshCw,
  Search,
  SearchX,
  Timer,
  Wrench,
  X,
} from "lucide-react";
import type { Agent, Provider, Run, SkillInfo, Stats, ToolInfo } from "../types";
import { api, ApiError } from "../lib/api";
import {
  formatCost,
  formatDuration,
  formatNumber,
  formatShortDate,
  truncate,
} from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";
import { RunInspector, StatusPill } from "../components/RunInspector";

interface HistoryPageProps {
  agents: Agent[];
  providers: Provider[];
  tools: ToolInfo[];
  skills: SkillInfo[];
  stats: Stats | null;
  runId: number | null;
  onOpenRun: (runId: number) => void;
  onCloseRun: () => void;
  onRefreshCore: () => Promise<void>;
  onGoChat: () => void;
}

type StatusFilter = "all" | "completed" | "failed" | "awaiting_approval";

export function HistoryPage({
  agents,
  providers,
  tools,
  skills,
  stats,
  runId,
  onOpenRun,
  onCloseRun,
  onRefreshCore,
  onGoChat,
}: HistoryPageProps) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [agentFilter, setAgentFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [reloadTick, setReloadTick] = useState(0);

  const [detailRun, setDetailRun] = useState<Run | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalError, setApprovalError] = useState("");

  useEffect(() => {
    void onRefreshCore();
  }, [onRefreshCore]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .runs({
        agentId: agentFilter === "all" ? undefined : agentFilter,
        status: statusFilter === "all" ? undefined : statusFilter,
        limit: 100,
      })
      .then((data) => {
        if (cancelled) return;
        setRuns(data.items);
        setTotal(data.total);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "تعذّر تحميل سجل التنفيذ. حاول مرة أخرى.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [agentFilter, statusFilter, reloadTick]);

  useEffect(() => {
    setApprovalError("");
    if (runId === null) {
      setDetailRun(null);
      setDetailLoading(false);
      setDetailError("");
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    setDetailError("");
    const cached = runs.find((item) => item.id === runId) ?? null;
    setDetailRun(cached);
    api
      .run(runId)
      .then((data) => {
        if (cancelled) return;
        setDetailRun(data);
      })
      .catch((err) => {
        if (cancelled) return;
        setDetailRun(null);
        setDetailError(err instanceof ApiError ? err.message : "تعذّر تحميل تفاصيل التنفيذ المطلوب.");
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // نعيد الجلب فقط عند تغيّر رقم التنفيذ المطلوب
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  useEffect(() => {
    if (runId === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseRun();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [runId, onCloseRun]);

  const refresh = async () => {
    setReloadTick((tick) => tick + 1);
    await onRefreshCore();
  };

  const decideApproval = async (
    targetRunId: number,
    decision: "approve" | "reject",
    note: string,
  ) => {
    setApprovalBusy(true);
    setApprovalError("");
    try {
      const updated = await api.approveRun(targetRunId, decision, note);
      setDetailRun(updated);
      setRuns((previous) => previous.map((run) => (run.id === updated.id ? updated : run)));
      setReloadTick((tick) => tick + 1);
      await onRefreshCore();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // حُسم القرار من نافذة أخرى؛ نجلب أحدث حالة بدلاً من إبقاء البطاقة القديمة.
        try {
          const latest = await api.run(targetRunId);
          setDetailRun(latest);
          setRuns((previous) =>
            previous.map((run) => (run.id === latest.id ? latest : run)),
          );
          setReloadTick((tick) => tick + 1);
          await onRefreshCore();
          setApprovalError(
            latest.status === "awaiting_approval"
              ? "تغيّرت حالة التنفيذ (رُبما حُسم القرار من نافذة أخرى). عُرضت أحدث حالة وطلب الموافقة الحالي."
              : "",
          );
          return;
        } catch {
          // إذا فشل جلب الحالة نعرض رسالة الخطأ الأصلية أدناه.
        }
      }
      setApprovalError(
        err instanceof ApiError
          ? err.message
          : "تعذّر إرسال قرار الموافقة إلى الخادم. تحقق من الاتصال ثم أعد المحاولة.",
      );
    } finally {
      setApprovalBusy(false);
    }
  };

  const filteredRuns = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return runs;
    const numeric = query.replace(/^#/, "");
    return runs.filter((run) => {
      return (
        String(run.id) === numeric ||
        run.task.toLowerCase().includes(query) ||
        run.agent_name.toLowerCase().includes(query) ||
        run.final_output.toLowerCase().includes(query) ||
        run.model.toLowerCase().includes(query)
      );
    });
  }, [runs, search]);

  const hasActiveFilters = statusFilter !== "all" || agentFilter !== "all" || search.trim() !== "";
  const clearFilters = () => {
    setStatusFilter("all");
    setAgentFilter("all");
    setSearch("");
  };

  return (
    <>
      <div className="page-scroll">
        <div className="page-container">
          <header className="page-head">
            <div>
              <span className="page-eyebrow">المراقبة</span>
              <h1>سجل التنفيذ</h1>
              <p>
                كل مهمة ينفّذها الوكلاء تُسجَّل هنا مع أثرها الكامل: الخطوات، استدعاءات الأدوات،
                الرموز المستهلكة، المدة، والتكلفة التقديرية. اختر أي تنفيذ لعرض تسلسله بالتفصيل.
              </p>
            </div>
            <div className="page-actions">
              <button type="button" className="btn btn-ghost" onClick={() => void refresh()} disabled={loading}>
                <RefreshCw size={16} className={loading ? "spin" : ""} />
                تحديث السجل
              </button>
              <button type="button" className="btn btn-primary" onClick={onGoChat}>
                مهمة جديدة
              </button>
            </div>
          </header>

          <section className="stats-grid" aria-label="مؤشرات التنفيذ المجمّعة">
            <div className="stat-card tone-teal">
              <span className="stat-icon">
                <Activity size={19} />
              </span>
              <div className="stat-body">
                <small>إجمالي التنفيذات</small>
                <strong>{formatNumber(stats?.runs_count ?? total)}</strong>
                <span>
                  {formatNumber(stats?.completed_count ?? 0)} مكتمل · {formatNumber(stats?.failed_count ?? 0)} فشل
                </span>
              </div>
            </div>
            <div className="stat-card tone-green">
              <span className="stat-icon">
                <CheckCircle2 size={19} />
              </span>
              <div className="stat-body">
                <small>نسبة النجاح</small>
                <strong>{stats ? `${stats.success_rate}%` : "—"}</strong>
                <span>من إجمالي المحاولات المسجّلة</span>
              </div>
            </div>
            <div className="stat-card tone-amber">
              <span className="stat-icon">
                <Timer size={19} />
              </span>
              <div className="stat-body">
                <small>متوسط المدة</small>
                <strong>{formatDuration(stats?.avg_duration_ms ?? 0)}</strong>
                <span>لكل مهمة من الطلب حتى الإجابة</span>
              </div>
            </div>
            <div className="stat-card tone-violet">
              <span className="stat-icon">
                <Hash size={19} />
              </span>
              <div className="stat-body">
                <small>إجمالي الرموز</small>
                <strong>{formatNumber(stats?.total_tokens ?? 0)}</strong>
                <span>
                  إدخال {formatNumber(stats?.input_tokens ?? 0)} · إخراج {formatNumber(stats?.output_tokens ?? 0)}
                </span>
              </div>
            </div>
            <div className="stat-card tone-sky">
              <span className="stat-icon">
                <Coins size={19} />
              </span>
              <div className="stat-body">
                <small>التكلفة التقديرية</small>
                <strong>
                  {!stats || stats.estimated_cost_usd === 0
                    ? "مجاني / تجريبي"
                    : formatCost(stats.estimated_cost_usd)}
                </strong>
                <span>وفق أسعار معلنة تقريبية لكل مليون رمز</span>
              </div>
            </div>
          </section>

          <section className="history-card" aria-label="جدول التنفيذات">
            <div className="history-toolbar">
              <div className="status-tabs" role="tablist" aria-label="تصفية حسب الحالة">
                {(
                  [
                    { key: "all", label: "الكل" },
                    { key: "awaiting_approval", label: "بانتظار الموافقة" },
                    { key: "completed", label: "مكتمل" },
                    { key: "failed", label: "فشل" },
                  ] as { key: StatusFilter; label: string }[]
                ).map((tab) => (
                  <button
                    key={tab.key}
                    type="button"
                    role="tab"
                    aria-selected={statusFilter === tab.key}
                    className={`status-tab ${statusFilter === tab.key ? "is-active" : ""}`}
                    onClick={() => setStatusFilter(tab.key)}
                  >
                    {tab.label}
                    {tab.key === "all" && (
                      <span>{formatNumber(stats?.runs_count ?? total)}</span>
                    )}
                    {tab.key === "completed" && (
                      <span>{formatNumber(stats?.completed_count ?? 0)}</span>
                    )}
                    {tab.key === "failed" && (
                      <span>{formatNumber(stats?.failed_count ?? 0)}</span>
                    )}
                  </button>
                ))}
              </div>
              <div className="toolbar-filters">
                <div className="search-box">
                  <Search size={15} />
                  <input
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder="ابحث برقم التنفيذ أو المهمة أو الوكيل…"
                    aria-label="البحث في سجل التنفيذ"
                  />
                  {search && (
                    <button type="button" onClick={() => setSearch("")} aria-label="مسح البحث">
                      <X size={14} />
                    </button>
                  )}
                </div>
                <select
                  className="select-input compact"
                  value={agentFilter}
                  onChange={(event) => setAgentFilter(event.target.value)}
                  aria-label="تصفية حسب الوكيل"
                >
                  <option value="all">كل الوكلاء</option>
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {error && (
              <div className="history-state error-state" role="alert">
                <AlertTriangle size={24} />
                <h3>تعذّر تحميل سجل التنفيذ</h3>
                <p>{error}</p>
                <button type="button" className="btn btn-ghost btn-small" onClick={() => void refresh()}>
                  إعادة المحاولة
                </button>
              </div>
            )}

            {!error && loading && runs.length === 0 && (
              <div className="history-state">
                <Loader2 size={26} className="spin" />
                <h3>جارٍ تحميل سجل التنفيذ…</h3>
                <p>نجلب أحدث المهام وآثارها من قاعدة البيانات المحلية.</p>
              </div>
            )}

            {!error && !loading && runs.length === 0 && !hasActiveFilters && (
              <div className="history-state">
                <span className="empty-panel-icon">
                  <HistoryIcon size={28} />
                </span>
                <h3>لم يُنفَّذ أي وكيل بعد</h3>
                <p>ابدأ مهمة من صفحة المحادثة، وسيظهر أثرها الكامل هنا فور اكتمالها.</p>
                <button type="button" className="btn btn-primary btn-small" onClick={onGoChat}>
                  ابدأ مهمة جديدة
                </button>
              </div>
            )}

            {!error && !loading && runs.length > 0 && filteredRuns.length === 0 && (
              <div className="history-state">
                <span className="empty-panel-icon">
                  <SearchX size={28} />
                </span>
                <h3>لا توجد نتائج مطابقة</h3>
                <p>جرّب تعديل كلمة البحث أو إزالة بعض عوامل التصفية.</p>
                <button type="button" className="btn btn-ghost btn-small" onClick={clearFilters}>
                  مسح عوامل التصفية
                </button>
              </div>
            )}

            {!error && filteredRuns.length > 0 && (
              <>
                <div className="table-scroll">
                  <table className="runs-table">
                    <thead>
                      <tr>
                        <th>التنفيذ</th>
                        <th>الوكيل</th>
                        <th>المهمة</th>
                        <th>الحالة</th>
                        <th className="num-col">الأدوات</th>
                        <th className="num-col">الرموز</th>
                        <th>المدة</th>
                        <th>الوقت</th>
                        <th aria-label="عرض التفاصيل" />
                      </tr>
                    </thead>
                    <tbody>
                      {filteredRuns.map((run) => {
                        const agent = agents.find((item) => item.id === run.agent_id);
                        const selected = runId === run.id;
                        return (
                          <tr
                            key={run.id}
                            className={selected ? "is-selected" : ""}
                            onClick={() => onOpenRun(run.id)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") {
                                event.preventDefault();
                                onOpenRun(run.id);
                              }
                            }}
                            tabIndex={0}
                            role="button"
                            aria-label={`عرض تفاصيل التنفيذ رقم ${run.id}`}
                          >
                            <td className="run-id-cell">#{run.id}</td>
                            <td>
                              <span className="table-agent">
                                <AgentAvatar
                                  icon={agent?.icon ?? "sparkles"}
                                  color={agent?.color ?? "teal"}
                                  size={28}
                                />
                                <span>{run.agent_name}</span>
                              </span>
                            </td>
                            <td className="task-cell">
                              <span title={run.task}>{truncate(run.task, 74)}</span>
                            </td>
                            <td>
                              <StatusPill status={run.status} small />
                            </td>
                            <td className="num-col">
                              <span className="table-num">
                                <Wrench size={13} />
                                {formatNumber(run.tool_calls)}
                              </span>
                            </td>
                            <td className="num-col">
                              {formatNumber(run.input_tokens + run.output_tokens)}
                            </td>
                            <td>{formatDuration(run.duration_ms)}</td>
                            <td className="time-cell">{formatShortDate(run.created_at)}</td>
                            <td className="chevron-cell">
                              <ChevronLeft size={17} />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <div className="history-foot">
                  <span>
                    عرض {formatNumber(filteredRuns.length)} من أصل{" "}
                    {formatNumber(search.trim() ? runs.length : Math.max(total, runs.length))} تنفيذ
                    {search.trim() ? " في الصفحة المحمّلة" : ""}
                    {total > runs.length && !search.trim()
                      ? " — الأحدث أولاً (نعرض أحدث 100 تنفيذ)"
                      : " — الأحدث أولاً"}
                  </span>
                </div>
              </>
            )}
          </section>
        </div>
      </div>

      {runId !== null && (
        <>
          <button
            type="button"
            className="drawer-scrim"
            onClick={onCloseRun}
            aria-label="إغلاق تفاصيل التنفيذ"
          />
          <aside className="run-drawer" aria-label="تفاصيل التنفيذ">
            {detailError ? (
              <div className="drawer-error">
                <button type="button" className="icon-btn drawer-close" onClick={onCloseRun} aria-label="إغلاق">
                  <X size={18} />
                </button>
                <span className="inspector-empty-icon">
                  <AlertTriangle size={24} />
                </span>
                <h3>تعذّر عرض التنفيذ</h3>
                <p>{detailError}</p>
                <button type="button" className="btn btn-ghost btn-small" onClick={onCloseRun}>
                  إغلاق
                </button>
              </div>
            ) : (
              <RunInspector
                variant="drawer"
                run={detailRun}
                providers={providers}
                tools={tools}
                skills={skills}
                loading={detailLoading && !detailRun}
                onClose={onCloseRun}
                onDecideApproval={decideApproval}
                approvalBusy={approvalBusy}
                approvalError={approvalError}
              />
            )}
          </aside>
        </>
      )}
    </>
  );
}
