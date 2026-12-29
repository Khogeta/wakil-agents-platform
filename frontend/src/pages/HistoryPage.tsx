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
  Workflow,
  Wrench,
  X,
} from "lucide-react";
import type {
  Agent,
  HistoryItem,
  Provider,
  Run,
  SkillInfo,
  Stats,
  ToolInfo,
  WorkflowRun,
} from "../types";
import { api, ApiError } from "../lib/api";
import {
  formatCost,
  formatDuration,
  formatNumber,
  formatShortDate,
  truncate,
} from "../lib/format";
import { AgentAvatar } from "../components/AgentAvatar";
import { OrchestrationInspector } from "../components/OrchestrationInspector";
import { RunInspector, StatusPill } from "../components/RunInspector";

interface HistoryPageProps {
  agents: Agent[];
  providers: Provider[];
  tools: ToolInfo[];
  skills: SkillInfo[];
  stats: Stats | null;
  runId: number | null;
  orchestrationId: number | null;
  onOpenRun: (runId: number) => void;
  onOpenOrchestration: (orchestrationId: number) => void;
  onCloseRun: () => void;
  onRefreshCore: () => Promise<void>;
  onGoChat: () => void;
}

type StatusFilter = "all" | "completed" | "failed" | "awaiting_approval";

function memberCountLabel(count: number): string {
  if (count <= 0) return "فريق";
  if (count === 1) return "وكيل واحد";
  if (count === 2) return "وكيلان";
  if (count <= 10) return `${count} وكلاء`;
  return `${count} وكيلاً`;
}

export function HistoryPage({
  agents,
  providers,
  tools,
  skills,
  stats,
  runId,
  orchestrationId,
  onOpenRun,
  onOpenOrchestration,
  onCloseRun,
  onRefreshCore,
  onGoChat,
}: HistoryPageProps) {
  const [items, setItems] = useState<HistoryItem[]>([]);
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

  const [detailOrchestration, setDetailOrchestration] = useState<WorkflowRun | null>(null);
  const [orchestrationLoading, setOrchestrationLoading] = useState(false);
  const [orchestrationError, setOrchestrationError] = useState("");
  const [orchestrationBusy, setOrchestrationBusy] = useState(false);
  const [orchestrationActionError, setOrchestrationActionError] = useState("");

  useEffect(() => {
    void onRefreshCore();
  }, [onRefreshCore]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .history({
        agentId: agentFilter === "all" ? undefined : agentFilter,
        status: statusFilter === "all" ? undefined : statusFilter,
        limit: 100,
      })
      .then((data) => {
        if (cancelled) return;
        setItems(data.items);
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
    setDetailRun(null);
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
    setOrchestrationActionError("");
    if (orchestrationId === null) {
      setDetailOrchestration(null);
      setOrchestrationLoading(false);
      setOrchestrationError("");
      return;
    }
    let cancelled = false;
    setOrchestrationLoading(true);
    setOrchestrationError("");
    setDetailOrchestration(null);
    api
      .workflowRun(orchestrationId)
      .then((data) => {
        if (cancelled) return;
        setDetailOrchestration(data);
      })
      .catch((err) => {
        if (cancelled) return;
        setDetailOrchestration(null);
        setOrchestrationError(
          err instanceof ApiError ? err.message : "تعذّر تحميل تفاصيل مهمة التنسيق المطلوبة.",
        );
      })
      .finally(() => {
        if (!cancelled) setOrchestrationLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [orchestrationId]);

  useEffect(() => {
    if (runId === null && orchestrationId === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseRun();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [runId, orchestrationId, onCloseRun]);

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
      setItems((previous) =>
        previous.map((item) =>
          item.kind === "run" && item.id === updated.id
            ? {
                ...item,
                status: updated.status,
                tool_calls: updated.tool_calls,
                input_tokens: updated.input_tokens,
                output_tokens: updated.output_tokens,
                duration_ms: updated.duration_ms,
                task: updated.task,
                agent_name: updated.agent_name,
              }
            : item,
        ),
      );
      setReloadTick((tick) => tick + 1);
      await onRefreshCore();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // حُسم القرار من نافذة أخرى؛ نجلب أحدث حالة بدلاً من إبقاء البطاقة القديمة.
        try {
          const latest = await api.run(targetRunId);
          setDetailRun(latest);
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

  const decideOrchestrationApproval = async (
    targetId: number,
    decision: "approve" | "reject",
    note: string,
  ) => {
    setOrchestrationBusy(true);
    setOrchestrationActionError("");
    try {
      const updated = await api.decideWorkflowApproval(targetId, decision, note);
      setDetailOrchestration(updated);
      setReloadTick((tick) => tick + 1);
      await onRefreshCore();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        try {
          const latest = await api.workflowRun(targetId);
          setDetailOrchestration(latest);
          setReloadTick((tick) => tick + 1);
          await onRefreshCore();
          setOrchestrationActionError(
            latest.status === "awaiting_approval"
              ? "تغيّرت حالة التنسيق (رُبما حُسم القرار من نافذة أخرى). عُرضت أحدث حالة وطلب الموافقة الحالي."
              : "",
          );
          return;
        } catch {
          // نعرض رسالة الخطأ الأصلية أدناه.
        }
      }
      setOrchestrationActionError(
        err instanceof ApiError
          ? err.message
          : "تعذّر إرسال قرار الموافقة إلى الخادم. تحقق من الاتصال ثم أعد المحاولة.",
      );
    } finally {
      setOrchestrationBusy(false);
    }
  };

  const resumeOrchestration = async (targetId: number) => {
    setOrchestrationBusy(true);
    setOrchestrationActionError("");
    try {
      const updated = await api.resumeWorkflowRun(targetId);
      setDetailOrchestration(updated);
      setReloadTick((tick) => tick + 1);
      await onRefreshCore();
    } catch (err) {
      setOrchestrationActionError(
        err instanceof ApiError
          ? err.message
          : "تعذّر استئناف التنسيق. تحاول مرة أخرى بعد التحقق من الاتصال.",
      );
    } finally {
      setOrchestrationBusy(false);
    }
  };

  const filteredItems = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return items;
    const numeric = query.replace(/^#/, "");
    return items.filter((item) => {
      return (
        String(item.id) === numeric ||
        item.task.toLowerCase().includes(query) ||
        item.agent_name.toLowerCase().includes(query) ||
        item.model.toLowerCase().includes(query)
      );
    });
  }, [items, search]);

  const hasActiveFilters = statusFilter !== "all" || agentFilter !== "all" || search.trim() !== "";
  const clearFilters = () => {
    setStatusFilter("all");
    setAgentFilter("all");
    setSearch("");
  };

  const openItem = (item: HistoryItem) => {
    if (item.kind === "orchestration") {
      onOpenOrchestration(item.id);
    } else {
      onOpenRun(item.id);
    }
  };

  const detailOpen = runId !== null || orchestrationId !== null;

  return (
    <>
      <div className="page-scroll">
        <div className="page-container">
          <header className="page-head">
            <div>
              <span className="page-eyebrow">المراقبة</span>
              <h1>سجل التنفيذ</h1>
              <p>سجل المهام مع الخطوات والأدوات والرموز والمدة والتكلفة.</p>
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
                <span>من إجمالي المحاولات</span>
              </div>
            </div>
            <div className="stat-card tone-amber">
              <span className="stat-icon">
                <Timer size={19} />
              </span>
              <div className="stat-body">
                <small>متوسط المدة</small>
                <strong>{formatDuration(stats?.avg_duration_ms ?? 0)}</strong>
                <span>لكل مهمة</span>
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
                <span>أسعار تقديرية</span>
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

            {!error && loading && items.length === 0 && (
              <div className="history-state">
                <Loader2 size={26} className="spin" />
                <h3>جارٍ تحميل سجل التنفيذ…</h3>
              </div>
            )}

            {!error && !loading && items.length === 0 && !hasActiveFilters && (
              <div className="history-state">
                <span className="empty-panel-icon">
                  <HistoryIcon size={28} />
                </span>
                <h3>لم يُنفَّذ أي وكيل بعد</h3>
                <p>ابدأ مهمة من صفحة المحادثة ليظهر أثرها هنا.</p>
                <button type="button" className="btn btn-primary btn-small" onClick={onGoChat}>
                  ابدأ مهمة جديدة
                </button>
              </div>
            )}

            {!error && !loading && items.length > 0 && filteredItems.length === 0 && (
              <div className="history-state">
                <span className="empty-panel-icon">
                  <SearchX size={28} />
                </span>
                <h3>لا توجد نتائج مطابقة</h3>
                <p>جرّب تعديل البحث أو إزالة بعض عوامل التصفية.</p>
                <button type="button" className="btn btn-ghost btn-small" onClick={clearFilters}>
                  مسح عوامل التصفية
                </button>
              </div>
            )}

            {!error && filteredItems.length > 0 && (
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
                      {filteredItems.map((item) => {
                        const agent = agents.find((entry) => entry.id === item.agent_id);
                        const isOrchestration = item.kind === "orchestration";
                        const selected =
                          item.kind === "run" ? runId === item.id : orchestrationId === item.id;
                        return (
                          <tr
                            key={`${item.kind}-${item.id}`}
                            className={`${selected ? "is-selected" : ""} ${
                              isOrchestration ? "is-orchestration" : ""
                            }`}
                            onClick={() => openItem(item)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") {
                                event.preventDefault();
                                openItem(item);
                              }
                            }}
                            tabIndex={0}
                            role="button"
                            aria-label={`عرض تفاصيل ${isOrchestration ? "تنسيق" : "تنفيذ"} رقم ${item.id}`}
                          >
                            <td className="run-id-cell">#{item.id}</td>
                            <td>
                              <span className="table-agent">
                                <AgentAvatar
                                  icon={agent?.icon ?? "sparkles"}
                                  color={agent?.color ?? "teal"}
                                  size={28}
                                />
                                <span className="table-agent-info">
                                  <span className="table-agent-name">{item.agent_name}</span>
                                  {isOrchestration && (
                                    <span
                                      className="history-kind-chip"
                                      title="مهمة تنسيق متعددة الوكلاء من المحادثة"
                                    >
                                      <Workflow size={11} />
                                      تنسيق · {memberCountLabel(item.member_count)}
                                    </span>
                                  )}
                                </span>
                              </span>
                            </td>
                            <td className="task-cell">
                              <span title={item.task}>{truncate(item.task, 74)}</span>
                            </td>
                            <td>
                              <StatusPill status={item.status} small />
                            </td>
                            <td className="num-col">
                              <span className="table-num">
                                <Wrench size={13} />
                                {formatNumber(item.tool_calls)}
                              </span>
                            </td>
                            <td className="num-col">
                              {formatNumber(item.input_tokens + item.output_tokens)}
                            </td>
                            <td>{formatDuration(item.duration_ms)}</td>
                            <td className="time-cell">{formatShortDate(item.created_at)}</td>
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
                    عرض {formatNumber(filteredItems.length)} من أصل{" "}
                    {formatNumber(search.trim() ? items.length : Math.max(total, items.length))} تنفيذ
                    {search.trim() ? " في الصفحة المحمّلة" : ""}
                    {total > items.length && !search.trim()
                      ? " — الأحدث أولاً (نعرض أحدث 100 تنفيذ)"
                      : " — الأحدث أولاً"}
                  </span>
                </div>
              </>
            )}
          </section>
        </div>
      </div>

      {detailOpen && (
        <>
          <button
            type="button"
            className="drawer-scrim"
            onClick={onCloseRun}
            aria-label="إغلاق تفاصيل التنفيذ"
          />
          <aside className="run-drawer" aria-label="تفاصيل التنفيذ">
            {orchestrationId !== null ? (
              orchestrationError ? (
                <div className="drawer-error">
                  <button type="button" className="icon-btn drawer-close" onClick={onCloseRun} aria-label="إغلاق">
                    <X size={18} />
                  </button>
                  <span className="inspector-empty-icon">
                    <AlertTriangle size={24} />
                  </span>
                  <h3>تعذّر عرض التنسيق</h3>
                  <p>{orchestrationError}</p>
                  <button type="button" className="btn btn-ghost btn-small" onClick={onCloseRun}>
                    إغلاق
                  </button>
                </div>
              ) : (
                <OrchestrationInspector
                  variant="drawer"
                  run={detailOrchestration}
                  agents={agents}
                  loading={orchestrationLoading && !detailOrchestration}
                  onClose={onCloseRun}
                  onDecideApproval={decideOrchestrationApproval}
                  approvalBusy={orchestrationBusy}
                  approvalError={orchestrationActionError}
                  onResume={resumeOrchestration}
                  resumeBusy={orchestrationBusy}
                  resumeError={orchestrationActionError}
                  onOpenRun={onOpenRun}
                />
              )
            ) : detailError ? (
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
                onRunUpdated={(updated) => {
                  setDetailRun(updated);
                  setItems((previous) =>
                    previous.map((item) =>
                      item.kind === "run" && item.id === updated.id
                        ? { ...item, status: updated.status, task: updated.task }
                        : item,
                    ),
                  );
                }}
              />
            )}
          </aside>
        </>
      )}
    </>
  );
}
