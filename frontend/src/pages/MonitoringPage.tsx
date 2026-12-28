import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cloud,
  Coins,
  Eye,
  EyeOff,
  Gauge,
  Hash,
  Loader2,
  PlugZap,
  RefreshCw,
  Save,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";
import type {
  DailyMetric,
  LangfuseSettings,
  LangfuseTestResult,
  MonitoringOverview,
  Provider,
} from "../types";
import { api, ApiError } from "../lib/api";
import {
  formatCost,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatShortDate,
  providerTitle,
  truncate,
} from "../lib/format";

interface MonitoringPageProps {
  providers: Provider[];
  onOpenRun: (runId: number) => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

const RANGE_OPTIONS = [7, 14, 30, 90] as const;
const RANGE_LABELS: Record<number, string> = {
  7: "7 أيام",
  14: "14 يوماً",
  30: "30 يوماً",
  90: "90 يوماً",
};

const dayFormatter = new Intl.DateTimeFormat("ar-EG", {
  day: "numeric",
  month: "short",
  calendar: "gregory",
  numberingSystem: "latn",
});

function formatPercent(value: number): string {
  return `${Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)}%`;
}

function dayLabel(raw: string): string {
  const date = new Date(`${raw}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? raw : dayFormatter.format(date);
}

function DailyChart({ daily }: { daily: DailyMetric[] }) {
  const maxRuns = Math.max(1, ...daily.map((day) => day.runs));
  const totalRuns = daily.reduce((sum, day) => sum + day.runs, 0);
  const totalTokens = daily.reduce((sum, day) => sum + day.tokens, 0);
  const first = daily[0];
  const last = daily[daily.length - 1];
  return (
    <div className="daily-chart">
      <div
        className="daily-bars"
        role="img"
        aria-label={`النشاط اليومي: ${formatNumber(totalRuns)} تنفيذ خلال ${formatNumber(daily.length)} أيام`}
      >
        {daily.map((day) => {
          const height = day.runs > 0 ? Math.max(7, Math.round((day.runs / maxRuns) * 100)) : 2;
          const title = `${dayLabel(day.date)} — ${formatNumber(day.runs)} تنفيذ (${formatNumber(
            day.completed,
          )} مكتمل، ${formatNumber(day.failed)} فشل، ${formatNumber(day.awaiting)} بانتظار الموافقة) — ${formatNumber(
            day.tokens,
          )} رمز — ${formatCost(day.cost_usd)}`;
          return (
            <div key={day.date} className="daily-column" title={title}>
              <div className="daily-bar" style={{ height: `${height}%` }}>
                {day.runs === 0 ? (
                  <span className="daily-seg seg-empty" />
                ) : (
                  <>
                    {day.completed > 0 && (
                      <span className="daily-seg seg-completed" style={{ flexGrow: day.completed }} />
                    )}
                    {day.failed > 0 && (
                      <span className="daily-seg seg-failed" style={{ flexGrow: day.failed }} />
                    )}
                    {day.awaiting > 0 && (
                      <span className="daily-seg seg-awaiting" style={{ flexGrow: day.awaiting }} />
                    )}
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <div className="daily-chart-axis">
        <span>{first ? dayLabel(first.date) : ""}</span>
        <span>
          {formatNumber(totalRuns)} تنفيذ · {formatNumber(totalTokens)} رمز
        </span>
        <span>{last ? dayLabel(last.date) : ""}</span>
      </div>
    </div>
  );
}

function defaultLangfuseHost(): string {
  return "https://cloud.langfuse.com";
}

export function MonitoringPage({ providers, onOpenRun, notify }: MonitoringPageProps) {
  const [days, setDays] = useState(14);
  const [overview, setOverview] = useState<MonitoringOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [snapshotBusy, setSnapshotBusy] = useState(false);

  const [langfuse, setLangfuse] = useState<LangfuseSettings | null>(null);
  const [lfLoading, setLfLoading] = useState(true);
  const [lfError, setLfError] = useState("");
  const [lfEnabled, setLfEnabled] = useState(false);
  const [lfHost, setLfHost] = useState(defaultLangfuseHost());
  const [lfPublicKey, setLfPublicKey] = useState("");
  const [lfSecretKey, setLfSecretKey] = useState("");
  const [showLfSecret, setShowLfSecret] = useState(false);
  const [lfSaving, setLfSaving] = useState(false);
  const [lfTesting, setLfTesting] = useState(false);
  const [lfExporting, setLfExporting] = useState(false);
  const [lfNotice, setLfNotice] = useState<{ tone: "ok" | "error"; message: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .monitoringOverview(days, 12)
      .then((data) => {
        if (!cancelled) setOverview(data);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "تعذّر تحميل مؤشرات المراقبة. تأكد من تشغيل الخادم ثم حاول مرة أخرى.",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days, reloadKey]);

  const applyLangfuseForm = useCallback((settings: LangfuseSettings) => {
    setLangfuse(settings);
    setLfEnabled(settings.enabled);
    setLfHost(settings.host || defaultLangfuseHost());
    setLfPublicKey(settings.public_key);
    setLfSecretKey("");
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLfLoading(true);
    api
      .langfuseSettings()
      .then((settings) => {
        if (!cancelled) applyLangfuseForm(settings);
      })
      .catch((err) => {
        if (cancelled) return;
        setLfError(
          err instanceof ApiError
            ? err.message
            : "تعذّر تحميل إعدادات Langfuse. حاول مرة أخرى.",
        );
      })
      .finally(() => {
        if (!cancelled) setLfLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [applyLangfuseForm]);

  const refreshLangfuseCounts = async () => {
    try {
      const settings = await api.langfuseSettings();
      setLangfuse(settings);
    } catch {
      // نُبقي آخر حالة معروضة إن فشل تحديث العدّادات.
    }
  };

  const takeSnapshot = async () => {
    if (snapshotBusy) return;
    setSnapshotBusy(true);
    try {
      await api.createMonitoringSnapshot(24);
      notify("تم حفظ لقطة مقاييس جديدة.", "success");
      setReloadKey((key) => key + 1);
    } catch (err) {
      notify(
        err instanceof ApiError ? err.message : "تعذّر حفظ لقطة المقاييس. حاول مرة أخرى.",
        "error",
      );
    } finally {
      setSnapshotBusy(false);
    }
  };

  const saveLangfuse = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (lfSaving) return;
    setLfSaving(true);
    setLfError("");
    setLfNotice(null);
    try {
      const settings = await api.saveLangfuseSettings({
        enabled: lfEnabled,
        host: lfHost.trim(),
        public_key: lfPublicKey.trim(),
        ...(lfSecretKey.trim() ? { secret_key: lfSecretKey.trim() } : {}),
      });
      applyLangfuseForm(settings);
      setLfNotice({ tone: "ok", message: "تم حفظ إعدادات Langfuse." });
      notify("تم حفظ إعدادات Langfuse.", "success");
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر حفظ إعدادات Langfuse. حاول مرة أخرى.";
      setLfError(message);
      notify(message, "error");
    } finally {
      setLfSaving(false);
    }
  };

  const testLangfuse = async () => {
    if (lfTesting) return;
    setLfTesting(true);
    setLfNotice(null);
    try {
      const result: LangfuseTestResult = await api.testLangfuse();
      const latency =
        result.ok && result.latency_ms > 0
          ? ` (${formatNumber(result.latency_ms)} مللي ثانية)`
          : "";
      setLfNotice({ tone: result.ok ? "ok" : "error", message: `${result.message}${latency}` });
    } catch (err) {
      setLfNotice({
        tone: "error",
        message:
          err instanceof ApiError ? err.message : "تعذّر اختبار الاتصال بـ Langfuse. حاول مرة أخرى.",
      });
    } finally {
      setLfTesting(false);
    }
  };

  const exportLangfuse = async () => {
    if (lfExporting) return;
    setLfExporting(true);
    setLfNotice(null);
    try {
      const result = await api.exportLangfuse(50);
      const detail = result.errors.length > 0 ? ` ${result.errors[0]}` : "";
      setLfNotice({
        tone: result.failed === 0 ? "ok" : "error",
        message: `${result.message}${detail}`,
      });
      notify(result.message, result.failed === 0 ? "success" : "info");
      await refreshLangfuseCounts();
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر تصدير التنفيذات إلى Langfuse. حاول مرة أخرى.";
      setLfNotice({ tone: "error", message });
      notify(message, "error");
    } finally {
      setLfExporting(false);
    }
  };

  const maxProviderRuns = useMemo(
    () => Math.max(1, ...(overview?.providers.map((item) => item.runs) ?? [1])),
    [overview],
  );

  const totals = overview?.totals;
  const quality = overview?.quality;
  const langfuseStatusLabel = langfuse?.enabled
    ? "مفعّل"
    : langfuse?.configured
      ? "مهيأ وغير مفعّل"
      : "غير مهيأ";
  const langfuseStatusClass = langfuse?.enabled ? "is-ready" : langfuse?.configured ? "is-warn" : "is-warn";

  return (
    <div className="page-scroll">
      <div className="page-container monitoring-page">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">القياس والتقييم</span>
            <h1>المراقبة</h1>
            <p>مؤشرات الأداء والجودة والكلفة مع تكامل Langfuse.</p>
          </div>
          <div className="page-actions monitoring-actions">
            <div className="monitoring-range" role="group" aria-label="الفترة الزمنية">
              {RANGE_OPTIONS.map((value) => (
                <button
                  key={value}
                  type="button"
                  className={`monitoring-range-btn ${days === value ? "is-active" : ""}`}
                  onClick={() => setDays(value)}
                  aria-pressed={days === value}
                >
                  {RANGE_LABELS[value]}
                </button>
              ))}
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => setReloadKey((key) => key + 1)}
              disabled={loading}
            >
              <RefreshCw size={15} className={loading ? "spin" : ""} />
              تحديث
            </button>
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void takeSnapshot()}
              disabled={snapshotBusy}
            >
              {snapshotBusy ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
              لقطة الآن
            </button>
          </div>
        </header>

        {error && overview && (
          <p className="inline-warning monitoring-error" role="alert">
            <AlertTriangle size={15} /> {error}
          </p>
        )}

        {!overview && loading && (
          <div className="monitoring-state">
            <Loader2 size={26} className="spin" />
            <p>جارٍ تحميل مؤشرات المراقبة…</p>
          </div>
        )}

        {!overview && !loading && error && (
          <div className="monitoring-state">
            <AlertTriangle size={26} />
            <p>{error}</p>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => setReloadKey((key) => key + 1)}
            >
              <RefreshCw size={15} /> إعادة المحاولة
            </button>
          </div>
        )}

        {overview && totals && quality && (
          <>
            <section className="stats-grid monitoring-kpis" aria-label="المؤشرات الرئيسية">
              <div className="stat-card tone-teal">
                <span className="stat-icon">
                  <Activity size={19} />
                </span>
                <div className="stat-body">
                  <small>إجمالي التنفيذات</small>
                  <strong>{formatNumber(totals.runs_count)}</strong>
                  <span>
                    {formatNumber(totals.completed_count)} مكتمل · {formatNumber(totals.failed_count)}{" "}
                    فشل · {formatNumber(totals.awaiting_count)} بانتظار الموافقة
                  </span>
                </div>
              </div>
              <div className="stat-card tone-green">
                <span className="stat-icon">
                  <CheckCircle2 size={19} />
                </span>
                <div className="stat-body">
                  <small>نسبة النجاح</small>
                  <strong>{formatPercent(totals.success_rate)}</strong>
                  <span>من إجمالي التنفيذات</span>
                </div>
              </div>
              <div className="stat-card tone-amber">
                <span className="stat-icon">
                  <Clock size={19} />
                </span>
                <div className="stat-body">
                  <small>متوسط المدة</small>
                  <strong>{formatDuration(totals.avg_duration_ms)}</strong>
                  <span>لكل تنفيذ</span>
                </div>
              </div>
              <div className="stat-card tone-violet">
                <span className="stat-icon">
                  <Hash size={19} />
                </span>
                <div className="stat-body">
                  <small>إجمالي الرموز</small>
                  <strong>{formatNumber(totals.total_tokens)}</strong>
                  <span>
                    إدخال {formatNumber(totals.input_tokens)} · إخراج{" "}
                    {formatNumber(totals.output_tokens)}
                  </span>
                </div>
              </div>
              <div className="stat-card tone-sky">
                <span className="stat-icon">
                  <Coins size={19} />
                </span>
                <div className="stat-body">
                  <small>التكلفة التقديرية</small>
                  <strong>{formatCost(totals.cost_usd)}</strong>
                  <span>أسعار تقديرية</span>
                </div>
              </div>
              <div className="stat-card tone-teal">
                <span className="stat-icon">
                  <ThumbsUp size={19} />
                </span>
                <div className="stat-body">
                  <small>رضا المستخدمين</small>
                  <strong>
                    {quality.rated_count > 0 ? formatPercent(quality.satisfaction_rate) : "—"}
                  </strong>
                  <span>
                    {quality.rated_count > 0
                      ? `${formatNumber(quality.positive_count)} إيجابي · ${formatNumber(
                          quality.negative_count,
                        )} سلبي`
                      : "لا توجد تقييمات بعد"}
                  </span>
                </div>
              </div>
            </section>

            <section className="monitoring-quality-grid" aria-label="مؤشرات الجودة">
              <div className="monitoring-quality-card">
                <span className="quality-card-icon tone-amber">
                  <Wrench size={16} />
                </span>
                <div>
                  <small>أخطاء الأدوات</small>
                  <strong>{formatPercent(quality.tool_error_rate)}</strong>
                  <span>
                    {formatNumber(quality.tool_errors)} من {formatNumber(totals.tool_calls)} استدعاء
                  </span>
                </div>
              </div>
              <div className="monitoring-quality-card">
                <span className="quality-card-icon tone-violet">
                  <AlertTriangle size={16} />
                </span>
                <div>
                  <small>الردود المقتطعة</small>
                  <strong>{formatPercent(quality.truncated_rate)}</strong>
                  <span>{formatNumber(quality.truncated_count)} من التنفيذات</span>
                </div>
              </div>
              <div className="monitoring-quality-card">
                <span className="quality-card-icon tone-sky">
                  <Gauge size={16} />
                </span>
                <div>
                  <small>طلبات الموافقة</small>
                  <strong>{formatNumber(quality.pending_approvals)}</strong>
                  <span>
                    {formatNumber(quality.approvals_approved)} معتمدة ·{" "}
                    {formatNumber(quality.approvals_rejected)} مرفوضة ·{" "}
                    {formatNumber(quality.pending_approvals)} معلّقة
                  </span>
                </div>
              </div>
              <div className="monitoring-quality-card">
                <span className="quality-card-icon tone-green">
                  <CheckCircle2 size={16} />
                </span>
                <div>
                  <small>التقييمات المسجّلة</small>
                  <strong>{formatNumber(quality.rated_count)}</strong>
                  <span>تقييم من المستخدمين خلال الفترة</span>
                </div>
              </div>
            </section>

            <div className="monitoring-main-grid">
              <section className="monitoring-card monitoring-chart-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>النشاط اليومي</h2>
                    <p>آخر {formatNumber(overview.range_days)} يوماً</p>
                  </div>
                  <div className="chart-legend" aria-label="مفتاح الرسم">
                    <span>
                      <i className="legend-dot seg-completed" /> مكتمل
                    </span>
                    <span>
                      <i className="legend-dot seg-failed" /> فشل
                    </span>
                    <span>
                      <i className="legend-dot seg-awaiting" /> بانتظار الموافقة
                    </span>
                  </div>
                </div>
                <DailyChart daily={overview.daily} />
              </section>

              <section className="monitoring-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>المزوّدون والنماذج</h2>
                    <p>توزيع التنفيذات</p>
                  </div>
                </div>
                {overview.providers.length === 0 ? (
                  <p className="monitoring-empty">لا توجد تنفيذات في الفترة المحددة.</p>
                ) : (
                  <div className="provider-breakdown">
                    {overview.providers.slice(0, 6).map((item) => (
                      <div key={`${item.provider}-${item.model}`} className="breakdown-row">
                        <div className="breakdown-row-head">
                          <strong>{providerTitle(providers, item.provider)}</strong>
                          <code dir="ltr">{item.model}</code>
                        </div>
                        <div className="breakdown-bar" aria-hidden="true">
                          <span
                            style={{
                              width: `${Math.max(5, Math.round((item.runs / maxProviderRuns) * 100))}%`,
                            }}
                          />
                        </div>
                        <div className="breakdown-row-meta">
                          <span>{formatNumber(item.runs)} تنفيذ</span>
                          <span>نجاح {formatPercent(item.success_rate)}</span>
                          <span>{formatNumber(item.total_tokens)} رمز</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>

            <div className="monitoring-lower-grid">
              <section className="monitoring-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>أداء الوكلاء</h2>
                    <p>التنفيذات والجودة حسب الوكيل</p>
                  </div>
                  <span className="monitoring-card-icon">
                    <Bot size={17} />
                  </span>
                </div>
                {overview.agents.length === 0 ? (
                  <p className="monitoring-empty">لا توجد بيانات وكلاء في الفترة.</p>
                ) : (
                  <div className="table-scroll">
                    <table className="monitoring-table">
                      <thead>
                        <tr>
                          <th>الوكيل</th>
                          <th className="num-col">التنفيذات</th>
                          <th className="num-col">النجاح</th>
                          <th className="num-col">متوسط المدة</th>
                          <th className="num-col">الرموز</th>
                          <th className="num-col">التكلفة</th>
                          <th className="num-col">الرضا</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.agents.map((agent) => (
                          <tr key={agent.agent_id}>
                            <td>
                              <strong>{agent.agent_name}</strong>
                            </td>
                            <td className="num-col">
                              {formatNumber(agent.runs)}
                              <span className="monitoring-cell-sub">
                                {formatNumber(agent.completed)} مكتمل · {formatNumber(agent.failed)}{" "}
                                فشل
                              </span>
                            </td>
                            <td className="num-col">{formatPercent(agent.success_rate)}</td>
                            <td className="num-col">{formatDuration(agent.avg_duration_ms)}</td>
                            <td className="num-col">{formatNumber(agent.total_tokens)}</td>
                            <td className="num-col">{formatCost(agent.cost_usd)}</td>
                            <td className="num-col">
                              {agent.rated_count > 0
                                ? formatPercent(agent.satisfaction_rate)
                                : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="monitoring-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>استخدام الأدوات</h2>
                    <p>الاستدعاءات والأخطاء</p>
                  </div>
                  <span className="monitoring-card-icon">
                    <Wrench size={17} />
                  </span>
                </div>
                {overview.tools.length === 0 ? (
                  <p className="monitoring-empty">لم تُستدعَ أدوات في الفترة.</p>
                ) : (
                  <div className="table-scroll">
                    <table className="monitoring-table">
                      <thead>
                        <tr>
                          <th>الأداة</th>
                          <th className="num-col">الاستدعاءات</th>
                          <th className="num-col">الأخطاء</th>
                          <th className="num-col">متوسط المدة</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.tools.map((tool) => (
                          <tr key={tool.tool}>
                            <td>
                              <code dir="ltr" className="monitoring-tool-code">
                                {tool.tool}
                              </code>
                            </td>
                            <td className="num-col">{formatNumber(tool.calls)}</td>
                            <td className="num-col">
                              {tool.errors > 0 ? (
                                <span className="monitoring-error-count">
                                  {formatNumber(tool.errors)}
                                </span>
                              ) : (
                                formatNumber(0)
                              )}
                            </td>
                            <td className="num-col">{formatDuration(tool.avg_duration_ms)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>

            <div className="monitoring-recent-grid">
              <section className="monitoring-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>أحدث التقييمات</h2>
                    <p>آراء المستخدمين في جودة الإجابات</p>
                  </div>
                  <span className="monitoring-card-icon">
                    <ThumbsUp size={17} />
                  </span>
                </div>
                {overview.recent_feedback.length === 0 ? (
                  <p className="monitoring-empty">
                    لا توجد تقييمات بعد. يمكنك تقييم الإجابات من المحادثة أو سجل التنفيذ.
                  </p>
                ) : (
                  <ul className="monitoring-activity-list">
                    {overview.recent_feedback.map((item) => (
                      <li key={`${item.run_id}-${item.updated_at}`} className="monitoring-activity-item">
                        <span
                          className={`feedback-mark ${item.rating === 1 ? "is-up" : "is-down"}`}
                          aria-hidden="true"
                        >
                          {item.rating === 1 ? <ThumbsUp size={14} /> : <ThumbsDown size={14} />}
                        </span>
                        <button
                          type="button"
                          className="monitoring-activity-main"
                          onClick={() => onOpenRun(item.run_id)}
                          title="عرض تفاصيل التنفيذ"
                        >
                          <span className="monitoring-activity-top">
                            <strong>{item.agent_name}</strong>
                            <small>
                              {item.updated_at ? formatShortDate(item.updated_at) : ""}
                            </small>
                          </span>
                          <span className="monitoring-activity-task">{truncate(item.task, 88)}</span>
                          {item.note && (
                            <span className="monitoring-activity-note">«{truncate(item.note, 120)}»</span>
                          )}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="monitoring-card">
                <div className="monitoring-card-head">
                  <div>
                    <h2>أحدث التنفيذات الفاشلة</h2>
                    <p>آخر الأخطاء خلال الفترة</p>
                  </div>
                  <span className="monitoring-card-icon is-danger">
                    <AlertTriangle size={17} />
                  </span>
                </div>
                {overview.recent_failures.length === 0 ? (
                  <p className="monitoring-empty">لا توجد تنفيذات فاشلة في الفترة المحددة.</p>
                ) : (
                  <ul className="monitoring-activity-list">
                    {overview.recent_failures.map((item) => (
                      <li key={item.run_id} className="monitoring-activity-item">
                        <span className="feedback-mark is-down" aria-hidden="true">
                          <AlertTriangle size={14} />
                        </span>
                        <button
                          type="button"
                          className="monitoring-activity-main"
                          onClick={() => onOpenRun(item.run_id)}
                          title="عرض تفاصيل التنفيذ"
                        >
                          <span className="monitoring-activity-top">
                            <strong>{item.agent_name}</strong>
                            <small>{formatShortDate(item.created_at)}</small>
                          </span>
                          <span className="monitoring-activity-task">{truncate(item.task, 80)}</span>
                          {item.error && (
                            <span className="monitoring-activity-error">{truncate(item.error, 120)}</span>
                          )}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            <section className="monitoring-card monitoring-snapshots">
              <div className="monitoring-card-head">
                <div>
                  <h2>القياسات الدورية</h2>
                  <p>لقطات محفوظة لمقاييس الجودة والكلفة</p>
                </div>
                <span className="monitoring-card-icon">
                  <Gauge size={17} />
                </span>
              </div>
              {overview.snapshots.length === 0 ? (
                <p className="monitoring-empty">
                  لا توجد لقطات محفوظة بعد. استخدم زر «لقطة الآن» لإنشاء أول لقطة.
                </p>
              ) : (
                <div className="table-scroll">
                  <table className="monitoring-table">
                    <thead>
                      <tr>
                        <th>الوقت</th>
                        <th>النافذة</th>
                        <th className="num-col">التنفيذات</th>
                        <th className="num-col">النجاح</th>
                        <th className="num-col">الرموز</th>
                        <th className="num-col">التكلفة</th>
                        <th className="num-col">الرضا</th>
                        <th>المصدر</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.snapshots.map((snapshot) => (
                        <tr key={snapshot.id}>
                          <td title={formatDateTime(snapshot.captured_at)}>
                            {formatShortDate(snapshot.captured_at)}
                          </td>
                          <td>{formatNumber(snapshot.window_hours)} ساعة</td>
                          <td className="num-col">{formatNumber(snapshot.runs_count)}</td>
                          <td className="num-col">{formatPercent(snapshot.success_rate)}</td>
                          <td className="num-col">{formatNumber(snapshot.total_tokens)}</td>
                          <td className="num-col">{formatCost(snapshot.cost_usd)}</td>
                          <td className="num-col">
                            {snapshot.rated_count > 0
                              ? formatPercent(snapshot.satisfaction_rate)
                              : "—"}
                          </td>
                          <td>
                            <span className={`snapshot-source ${snapshot.source === "manual" ? "is-manual" : ""}`}>
                              {snapshot.source === "manual" ? "يدوية" : "دورية"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="monitoring-card langfuse-card" aria-labelledby="langfuse-title">
              <div className="monitoring-card-head">
                <span className="monitoring-card-icon">
                  <Cloud size={18} />
                </span>
                <div>
                  <h2 id="langfuse-title">تكامل Langfuse</h2>
                  <p>تصدير آثار التنفيذ والتقييمات إلى Langfuse للمراقبة المتقدمة.</p>
                </div>
                <span className={`ready-pill ${langfuseStatusClass}`}>
                  <i /> {lfLoading ? "جارٍ التحميل…" : langfuseStatusLabel}
                </span>
              </div>

              {lfError && (
                <p className="inline-warning langfuse-error" role="alert">
                  <AlertTriangle size={15} /> {lfError}
                </p>
              )}

              <div className="langfuse-grid">
                <form className="langfuse-form" onSubmit={(event) => void saveLangfuse(event)}>
                  <div className="switch-row langfuse-switch">
                    <div>
                      <strong>تصدير التنفيذات تلقائياً</strong>
                      <p>يُصدَّر كل تنفيذ مكتمل أو فاشل بعد انتهائه مباشرة.</p>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={lfEnabled}
                      aria-label="تفعيل التصدير التلقائي إلى Langfuse"
                      className={`switch ${lfEnabled ? "is-on" : ""}`}
                      onClick={() => setLfEnabled((value) => !value)}
                      disabled={lfSaving}
                    >
                      <span />
                    </button>
                  </div>

                  <div className="field-grid two">
                    <div className="field">
                      <label htmlFor="langfuse-public-key">Public Key</label>
                      <input
                        id="langfuse-public-key"
                        className="text-input"
                        dir="ltr"
                        value={lfPublicKey}
                        onChange={(event) => {
                          setLfPublicKey(event.target.value);
                          setLfError("");
                        }}
                        placeholder="pk-lf-..."
                        maxLength={256}
                        autoComplete="off"
                        spellCheck={false}
                        disabled={lfSaving}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="langfuse-secret-key">Secret Key</label>
                      <div className="secret-input">
                        <input
                          id="langfuse-secret-key"
                          className="text-input"
                          dir="ltr"
                          type={showLfSecret ? "text" : "password"}
                          value={lfSecretKey}
                          onChange={(event) => {
                            setLfSecretKey(event.target.value);
                            setLfError("");
                          }}
                          placeholder={
                            langfuse?.has_secret_key
                              ? "محفوظ — أدخل قيمة جديدة للاستبدال"
                              : "sk-lf-..."
                          }
                          maxLength={512}
                          autoComplete="off"
                          spellCheck={false}
                          disabled={lfSaving}
                        />
                        <button
                          type="button"
                          className="icon-btn secret-toggle"
                          onClick={() => setShowLfSecret((value) => !value)}
                          aria-label={showLfSecret ? "إخفاء المفتاح السري" : "إظهار المفتاح السري"}
                          title={showLfSecret ? "إخفاء المفتاح السري" : "إظهار المفتاح السري"}
                          disabled={lfSaving}
                        >
                          {showLfSecret ? <EyeOff size={17} /> : <Eye size={17} />}
                        </button>
                      </div>
                      <span className="field-hint">
                        {langfuse?.has_secret_key
                          ? `المفتاح السري محفوظ ومقنّع (${langfuse.secret_key_masked}).`
                          : "يُحفظ محلياً ولا يُعرض كاملاً بعد الحفظ."}
                      </span>
                    </div>
                  </div>

                  <div className="field">
                    <label htmlFor="langfuse-host">عنوان خدمة Langfuse</label>
                    <input
                      id="langfuse-host"
                      className="text-input"
                      dir="ltr"
                      value={lfHost}
                      onChange={(event) => {
                        setLfHost(event.target.value);
                        setLfError("");
                      }}
                      placeholder="https://cloud.langfuse.com"
                      maxLength={500}
                      autoComplete="off"
                      spellCheck={false}
                      disabled={lfSaving}
                    />
                  </div>

                  <div className="langfuse-actions">
                    <button
                      type="submit"
                      className="btn btn-primary btn-small"
                      disabled={lfSaving || lfLoading}
                    >
                      {lfSaving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
                      حفظ الإعدادات
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-small"
                      onClick={() => void testLangfuse()}
                      disabled={lfTesting || lfSaving || lfLoading}
                    >
                      {lfTesting ? (
                        <Loader2 size={15} className="spin" />
                      ) : (
                        <PlugZap size={15} />
                      )}
                      اختبار الاتصال
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-small"
                      onClick={() => void exportLangfuse()}
                      disabled={
                        lfExporting ||
                        lfSaving ||
                        lfLoading ||
                        !langfuse?.configured ||
                        (langfuse?.pending_export_count ?? 0) === 0
                      }
                    >
                      {lfExporting ? (
                        <Loader2 size={15} className="spin" />
                      ) : (
                        <Activity size={15} />
                      )}
                      تصدير غير المصدَّر ({formatNumber(langfuse?.pending_export_count ?? 0)})
                    </button>
                  </div>

                  {lfNotice && (
                    <p
                      className={`langfuse-notice ${lfNotice.tone === "ok" ? "is-ok" : "is-error"}`}
                      role="status"
                    >
                      {lfNotice.tone === "ok" ? (
                        <CheckCircle2 size={15} />
                      ) : (
                        <AlertTriangle size={15} />
                      )}
                      <span>{lfNotice.message}</span>
                    </p>
                  )}
                </form>

                <aside className="langfuse-status" aria-label="حالة تصدير Langfuse">
                  <div className="langfuse-stat">
                    <span>تم تصديره</span>
                    <strong>{formatNumber(langfuse?.exported_count ?? 0)}</strong>
                  </div>
                  <div className="langfuse-stat">
                    <span>بانتظار التصدير</span>
                    <strong>{formatNumber(langfuse?.pending_export_count ?? 0)}</strong>
                  </div>
                  <div className="langfuse-stat">
                    <span>فشل التصدير</span>
                    <strong>{formatNumber(langfuse?.failed_count ?? 0)}</strong>
                  </div>
                  <p className="langfuse-last">
                    {langfuse?.last_export_at
                      ? `آخر تصدير: ${formatShortDate(langfuse.last_export_at)}`
                      : "لم يُصدَّر أي تنفيذ بعد."}
                  </p>
                  {langfuse?.source === "env" && (
                    <p className="field-hint">الإعدادات محمّلة من متغيرات البيئة.</p>
                  )}
                </aside>
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
