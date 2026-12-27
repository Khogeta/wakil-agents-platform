import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  Clock,
  Eye,
  EyeOff,
  ExternalLink,
  Globe,
  Info,
  KeyRound,
  Loader2,
  LogIn,
  Pencil,
  Plug,
  PlugZap,
  Plus,
  Power,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unlink,
  X,
} from "lucide-react";
import type {
  Integration,
  IntegrationAuthType,
  IntegrationKind,
  IntegrationPayload,
  IntegrationTestResult,
  IntegrationUpdatePayload,
  OAuthStatus,
} from "../types";
import { api, ApiError } from "../lib/api";
import {
  authTypeLabel,
  formatDateTime,
  formatNumber,
  integrationKindLabel,
  prettyJson,
  relativeTime,
} from "../lib/format";
import { safeDomId } from "../lib/tools";

type Notify = (message: string, tone?: "success" | "error" | "info") => void;

interface IntegrationsPageProps {
  integrations: Integration[];
  onRefresh: () => Promise<void>;
  onManageAgents: () => void;
  notify: Notify;
}

const GUIDE_STEPS = [
  {
    icon: Plug,
    title: "بروتوكول MCP",
    text: "أضف خادم MCP عبر Streamable HTTP، ثم اختبر الاتصال ليتعرّف «وكيل» تلقائياً على أدوات الخادم ويضيفها إلى سجل الأدوات وأدوات الوكلاء. ويدعم «وكيل» ربط الحساب عبر OAuth في المتصفح بتسجيل عميل تلقائي (DCR) أو Client ID وClient Secret يدويين لمزوّدين مثل Google Drive.",
  },
  {
    icon: Globe,
    title: "واجهات REST",
    text: "اربط أي واجهة REST بعنوان وطريقة ومخطط مدخلات واضح. تُستبدل معاملات المسار بين أقواس مثل {id} من وسائط الأداة، ويُرسل الباقي كمعاملات استعلام أو جسم JSON.",
  },
  {
    icon: ShieldCheck,
    title: "موافقة بشرية للعمليات الحساسة",
    text: "عند تفعيل الموافقة يتوقف التنفيذ قبل كل استدعاء خارجي وتُحفظ حالته، ثم يستأنف من حيث توقف بعد موافقتك أو رفضك، ويُسجَّل القرار في أثر التنفيذ.",
  },
  {
    icon: KeyRound,
    title: "الأسرار تبقى محلية",
    text: "رموز المصادقة تُحفظ في قاعدة SQLite المحلية ولا تُعاد كاملة إلى المتصفح؛ تظهر آخر أربعة أحرف فقط للتحقق. لا تضع الأسرار في الترويسات المخصصة أو العنوان.",
  },
];

const EMPTY_SCHEMA_TEXT = '{\n  "type": "object",\n  "properties": {}\n}';

const REST_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"];

interface FormState {
  name: string;
  description: string;
  kind: IntegrationKind;
  endpoint: string;
  auth_type: IntegrationAuthType;
  auth_header: string;
  auth_secret: string;
  oauth_client_id: string;
  oauth_client_secret: string;
  headersText: string;
  rest_method: string;
  tool_name: string;
  tool_description: string;
  input_schema: string;
  approval_required: boolean;
  enabled: boolean;
  clearSecret: boolean;
  clearOauthSecret: boolean;
}

const EMPTY_FORM: FormState = {
  name: "",
  description: "",
  kind: "mcp",
  endpoint: "",
  auth_type: "none",
  auth_header: "X-API-Key",
  auth_secret: "",
  oauth_client_id: "",
  oauth_client_secret: "",
  headersText: "",
  rest_method: "POST",
  tool_name: "",
  tool_description: "",
  input_schema: EMPTY_SCHEMA_TEXT,
  approval_required: true,
  enabled: true,
  clearSecret: false,
  clearOauthSecret: false,
};

function parseHeaders(text: string): Record<string, string> {
  const headers: Record<string, string> = {};
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const index = line.indexOf(":");
    if (index <= 0) {
      throw new Error(`صيغة الترويسة «${line}» غير صالحة. اكتب كل ترويسة في سطر بصيغة Name: Value.`);
    }
    const name = line.slice(0, index).trim();
    const value = line.slice(index + 1).trim();
    if (!name) {
      throw new Error("اسم الترويسة لا يمكن أن يكون فارغاً.");
    }
    headers[name] = value;
  }
  return headers;
}

function parseSchemaInput(text: string): { value: Record<string, unknown> | null; error: string } {
  const trimmed = text.trim();
  if (!trimmed) return { value: null, error: "" };
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {
        value: null,
        error: "مخطط المدخلات يجب أن يكون كائن JSON (يبدأ بـ { وينتهي بـ }) يصف حقول الأداة.",
      };
    }
    return { value: parsed as Record<string, unknown>, error: "" };
  } catch {
    return {
      value: null,
      error: "مخطط المدخلات ليس JSON صالحاً. تحقق من الأقواس والفواصل وعلامات الاقتباس.",
    };
  }
}

function formFromIntegration(integration: Integration): FormState {
  const schema = integration.input_schema;
  const schemaText =
    schema && Object.keys(schema).length > 0 ? prettyJson(schema) : EMPTY_SCHEMA_TEXT;
  const headersText = Object.entries(integration.headers ?? {})
    .map(([name, value]) => `${name}: ${value}`)
    .join("\n");
  return {
    name: integration.name,
    description: integration.description,
    kind: integration.kind,
    endpoint: integration.endpoint,
    auth_type: integration.auth_type,
    auth_header: integration.auth_header || "X-API-Key",
    auth_secret: "",
    oauth_client_id: integration.oauth_client_id || "",
    oauth_client_secret: "",
    headersText,
    rest_method: integration.rest_method || "POST",
    tool_name: integration.tool_name,
    tool_description: integration.tool_description,
    input_schema: schemaText,
    approval_required: integration.approval_required,
    enabled: integration.enabled,
    clearSecret: false,
    clearOauthSecret: false,
  };
}

// ------------------------------ بطاقة التكامل ------------------------------

function IntegrationCard({
  integration,
  onEdit,
  onChanged,
  notify,
}: {
  integration: Integration;
  onEdit: (integration: Integration) => void;
  onChanged: () => Promise<void>;
  notify: Notify;
}) {
  const [testing, setTesting] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [testResult, setTestResult] = useState<IntegrationTestResult | null>(null);
  const [error, setError] = useState("");
  const [toolsOpen, setToolsOpen] = useState(false);
  const [oauthBusy, setOauthBusy] = useState(false);
  const [oauthFlow, setOauthFlow] = useState<OAuthStatus | null>(null);
  const [oauthNotice, setOauthNotice] = useState<{
    tone: "success" | "error" | "info";
    message: string;
  } | null>(null);

  const isMcp = integration.kind === "mcp";
  const isOAuth = integration.auth_type === "oauth";
  const oauthPending =
    oauthFlow?.status === "pending" || oauthFlow?.status === "exchanging";
  const busy = testing || toggling || deleting || oauthBusy;
  const statusConnected = integration.enabled && integration.last_status === "connected";
  const statusError = integration.enabled && integration.last_status === "error";
  const tone = isMcp ? "violet" : "amber";
  const toolsListId = safeDomId("integration-tools", integration.id);
  const toolsTitle = isMcp
    ? `أدوات الخادم المكتشفة (${formatNumber(integration.tools_count)})`
    : "أداة REST المسجّلة";
  const hasTools = integration.tools.length > 0;

  // عند فتح الصفحة أثناء وجود محاولة ربط جارية (مثلاً بعد إعادة تحميل) نستأنف عرضها ومتابعتها.
  useEffect(() => {
    if (!isOAuth) return;
    let cancelled = false;
    api
      .oauthStatus(integration.id)
      .then((status) => {
        if (cancelled) return;
        if (status.status === "pending" || status.status === "exchanging") {
          setOauthFlow(status);
        }
      })
      .catch(() => {
        // تجاهل فشل الفحص الأولي؛ يمكن بدء الربط يدوياً.
      });
    return () => {
      cancelled = true;
    };
  }, [isOAuth, integration.id]);

  // متابعة حالة التدفق الجاري كل 1.5 ثانية حتى ينجح الربط أو يفشل أو يُلغى.
  useEffect(() => {
    if (!oauthFlow || !oauthFlow.state) return;
    if (oauthFlow.status !== "pending" && oauthFlow.status !== "exchanging") return;
    let stopped = false;
    const state = oauthFlow.state;
    const timer = window.setInterval(() => {
      api
        .oauthStatus(integration.id, state)
        .then(async (status) => {
          if (stopped) return;
          if (status.status === "pending" || status.status === "exchanging") {
            setOauthFlow(status);
            return;
          }
          window.clearInterval(timer);
          if (status.status === "success") {
            setOauthFlow(null);
            setError("");
            const message =
              status.message || `تم ربط الحساب بنجاح وتفعيل التكامل «${integration.name}».`;
            setOauthNotice({ tone: "success", message });
            notify(message, "success");
            await onChanged();
            return;
          }
          if (status.status === "cancelled") {
            setOauthFlow(null);
            setOauthNotice({
              tone: "info",
              message: status.message || "أُلغي انتظار تسجيل الدخول عبر المتصفح.",
            });
            return;
          }
          setOauthFlow(null);
          const message =
            status.message || "تعذّر إكمال ربط الحساب عبر المتصفح. أعد المحاولة.";
          setOauthNotice({ tone: "error", message });
          setError(message);
          notify(message, "error");
          await onChanged();
        })
        .catch((err: unknown) => {
          if (stopped) return;
          window.clearInterval(timer);
          setOauthFlow(null);
          const message =
            err instanceof ApiError
              ? err.message
              : "تعذّرت متابعة حالة ربط الحساب. حدّث الصفحة ثم أعد المحاولة.";
          setError(message);
        });
    }, 1500);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [oauthFlow, integration.id, integration.name, onChanged, notify]);

  const startOAuth = async () => {
    setOauthBusy(true);
    setError("");
    setTestResult(null);
    setOauthNotice(null);
    try {
      const result = await api.startOAuth(integration.id, {
        open_browser: true,
        return_origin: window.location.origin,
      });
      const pendingMessage = result.browser_opened
        ? "فُتح المتصفح لتسجيل الدخول. أكمل تسجيل الدخول والموافقة ثم ستكتمل العودة تلقائياً إلى «وكيل»."
        : "تعذّر فتح المتصفح تلقائياً. اضغط «فتح صفحة تسجيل الدخول» لإكمال الربط يدوياً.";
      setOauthFlow({
        integration_id: result.integration_id,
        state: result.state,
        status: "pending",
        message: pendingMessage,
        authorization_url: result.authorization_url,
      });
      notify(
        result.browser_opened
          ? `فُتح المتصفح لربط الحساب بالتكامل «${integration.name}». أكمل تسجيل الدخول ثم عُد إلى «وكيل».`
          : "تعذّر فتح المتصفح تلقائياً؛ استخدم رابط «فتح صفحة تسجيل الدخول» الظاهر في البطاقة.",
        "info",
      );
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : "تعذّر بدء ربط الحساب عبر OAuth. تحقق من العنوان وإعدادات العميل ثم أعد المحاولة.";
      setError(message);
      setOauthNotice({ tone: "error", message });
    } finally {
      setOauthBusy(false);
    }
  };

  const cancelOAuth = async () => {
    setOauthBusy(true);
    setError("");
    try {
      const status = await api.cancelOAuth(integration.id);
      setOauthFlow(null);
      if (status.message) {
        setOauthNotice({ tone: "info", message: status.message });
      }
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر إلغاء انتظار تسجيل الدخول.";
      setError(message);
    } finally {
      setOauthBusy(false);
    }
  };

  const disconnectOAuth = async () => {
    setOauthBusy(true);
    setError("");
    setOauthNotice(null);
    try {
      const updated = await api.disconnectOAuth(integration.id);
      setOauthFlow(null);
      await onChanged();
      notify(
        `فُصل حساب OAuth عن التكامل «${updated.name}» ومُسحت رموزه المحلية. يمكنك إعادة الربط في أي وقت.`,
        "success",
      );
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : "تعذّر فصل حساب OAuth. حاول مرة أخرى.";
      setError(message);
    } finally {
      setOauthBusy(false);
    }
  };

  const test = async () => {
    setTesting(true);
    setError("");
    setTestResult(null);
    try {
      const result = await api.testIntegration(integration.id);
      setTestResult(result);
      await onChanged();
      notify(
        result.message,
        result.ok ? "success" : "error",
      );
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر اختبار اتصال التكامل. تحقق من العنوان ثم أعد المحاولة.";
      setError(message);
      setTestResult(null);
    } finally {
      setTesting(false);
    }
  };

  const toggle = async () => {
    setToggling(true);
    setError("");
    try {
      const nextEnabled = !integration.enabled;
      const updated = await api.updateIntegration(integration.id, { enabled: nextEnabled });
      await onChanged();
      notify(
        nextEnabled
          ? `تم تفعيل التكامل «${updated.name}» وأصبحت أدواته متاحة للوكلاء.`
          : `تم تعطيل التكامل «${updated.name}»؛ اختفت أدواته من الكتالوج وبقيت إعداداته محفوظة.`,
        "success",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "تعذّر تغيير حالة التكامل. حاول مرة أخرى.");
    } finally {
      setToggling(false);
    }
  };

  const remove = async () => {
    setDeleting(true);
    setError("");
    try {
      const result = await api.deleteIntegration(integration.id);
      setConfirmDelete(false);
      await onChanged();
      notify(result.message, "success");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "تعذّر حذف التكامل. حاول مرة أخرى.");
      setDeleting(false);
    }
  };

  return (
    <article
      className={`integration-card tone-${tone} ${integration.enabled ? "" : "is-disabled"} ${
        statusError ? "has-error" : ""
      }`}
    >
      <div className="integration-card-head">
        <span className="integration-card-icon">{isMcp ? <Plug size={22} /> : <Globe size={22} />}</span>
        <div className="integration-card-title">
          <h2>{integration.name}</h2>
          <p>{integration.description || "دون وصف مضاف."}</p>
        </div>
        {!integration.enabled ? (
          <span className="ready-pill is-disabled">
            <Power size={12} /> معطّل
          </span>
        ) : oauthPending ? (
          <span className="ready-pill is-warn">
            <Loader2 size={12} className="spin" /> بانتظار تسجيل الدخول
          </span>
        ) : isOAuth && !integration.oauth_connected ? (
          <span className="ready-pill is-warn">
            <KeyRound size={12} /> غير مرتبط
          </span>
        ) : statusConnected ? (
          <span className="ready-pill is-ready">
            <i /> متصل
          </span>
        ) : statusError ? (
          <span className="ready-pill is-error">
            <AlertTriangle size={12} /> خطأ اتصال
          </span>
        ) : (
          <span className="ready-pill is-warn">
            <Clock size={12} /> غير مختبر
          </span>
        )}
      </div>

      <div className="integration-endpoint">
        <span className="integration-label">
          {isMcp ? "عنوان خادم MCP (Streamable HTTP)" : `عنوان REST — ${integration.rest_method}`}
        </span>
        <code dir="ltr">{integration.endpoint}</code>
      </div>

      <div className="integration-tags">
        <span className="tool-tag">{isMcp ? "بروتوكول MCP" : "واجهة REST"}</span>
        {!isMcp && <span className="tool-tag is-soft">{integration.rest_method}</span>}
        <span className="tool-tag is-soft">{authTypeLabel(integration.auth_type)}</span>
        <span className={`tool-tag ${integration.approval_required ? "is-warn" : "is-soft"}`}>
          {integration.approval_required ? "تتطلب موافقة بشرية" : "تنفيذ مباشر دون موافقة"}
        </span>
      </div>

      <div className="integration-security">
        <KeyRound size={15} />
        <div>
          {integration.auth_type === "oauth" ? (
            <>
              {integration.oauth_connected ? (
                <span>
                  حساب OAuth مرتبط ومحفوظ محلياً
                  {integration.oauth_has_refresh_token
                    ? " مع رمز تجديد يُحدَّث تلقائياً قبل انتهاء الصلاحية."
                    : " دون رمز تجديد؛ ستحتاج إلى إعادة الربط عند انتهاء صلاحية رمز الوصول."}
                </span>
              ) : (
                <span>
                  لم يُربط حساب OAuth بعد. اضغط «ربط الحساب عبر المتصفح» لتسجيل الدخول
                  وتفعيل التكامل واكتشاف أدواته تلقائياً.
                </span>
              )}
              {integration.oauth_token_expires_at && integration.oauth_connected && (
                <small>
                  صلاحية رمز الوصول حتى:{" "}
                  <code dir="ltr">{formatDateTime(integration.oauth_token_expires_at)}</code>
                </small>
              )}
              <small>
                {integration.oauth_client_id ? (
                  integration.oauth_client_source === "dynamic" ? (
                    <>
                      عميل OAuth مسجَّل تلقائياً (DCR):{" "}
                      <code dir="ltr">{integration.oauth_client_id}</code>
                    </>
                  ) : (
                    <>
                      OAuth Client ID محفوظ محلياً:{" "}
                      <code dir="ltr">{integration.oauth_client_id}</code>
                      {integration.oauth_has_client_secret
                        ? " · Client Secret محفوظ ومقنّع."
                        : " · دون Client Secret."}
                    </>
                  )
                ) : (
                  "لم يُضبط OAuth Client ID؛ سيُستخدم التسجيل الديناميكي (DCR) إن كان الخادم يدعمه، أو أضفه من «تعديل الإعدادات»."
                )}
              </small>
              {integration.oauth_scope && (
                <small>
                  النطاقات الممنوحة: <code dir="ltr">{integration.oauth_scope}</code>
                </small>
              )}
            </>
          ) : integration.auth_type === "none" ? (
            <span>دون مصادقة: لن يُرسل أي رمز إلى الخدمة الخارجية.</span>
          ) : integration.has_auth_secret ? (
            <span>
              {integration.auth_type === "header"
                ? `رمز الترويسة «${integration.auth_header}» محفوظ محلياً:`
                : "رمز Bearer محفوظ محلياً:"}{" "}
              <code dir="ltr">{integration.auth_secret_masked}</code>
            </span>
          ) : (
            <span>لم يُحفظ رمز مصادقة بعد لهذا التكامل.</span>
          )}
          {Object.keys(integration.headers ?? {}).length > 0 && (
            <small>
              ترويسات إضافية: {Object.keys(integration.headers).join("، ")}
            </small>
          )}
        </div>
      </div>

      {integration.last_error && (
        <div className="integration-last-error" role="alert">
          <AlertTriangle size={15} />
          <div>
            <strong>آخر محاولة اتصال فشلت</strong>
            <p>{integration.last_error}</p>
          </div>
        </div>
      )}

      {isOAuth && oauthPending && oauthFlow && (
        <div className="oauth-pending" role="status" aria-live="polite">
          <span className="oauth-pending-icon" aria-hidden="true">
            <Loader2 size={20} className="spin" />
          </span>
          <div className="oauth-pending-body">
            <strong>بانتظار تسجيل الدخول في المتصفح</strong>
            <p>{oauthFlow.message}</p>
            <small>
              أبقِ هذه الصفحة مفتوحة؛ تُتابع الحالة تلقائياً وتُفعَّل الأدوات فور إكمال تسجيل
              الدخول. إن أُغلق المتصفح قبل إكمال الربط فاستخدم الرابط أدناه.
            </small>
            <div className="oauth-pending-actions">
              {oauthFlow.authorization_url && (
                <a
                  className="btn btn-primary btn-small"
                  href={oauthFlow.authorization_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <ExternalLink size={14} /> فتح صفحة تسجيل الدخول
                </a>
              )}
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => void cancelOAuth()}
                disabled={oauthBusy}
              >
                {oauthBusy ? <Loader2 size={14} className="spin" /> : <X size={14} />}
                إلغاء الانتظار
              </button>
            </div>
          </div>
        </div>
      )}

      {oauthNotice && (
        <div
          className={`provider-test-result ${
            oauthNotice.tone === "error" ? "is-fail" : "is-ok"
          }`}
          role="status"
        >
          <span className="provider-test-line">
            {oauthNotice.tone === "error" ? (
              <AlertTriangle size={15} />
            ) : (
              <CheckCircle2 size={15} />
            )}
            <span>{oauthNotice.message}</span>
          </span>
        </div>
      )}

      <div className={`integration-tools ${toolsOpen ? "is-open" : ""}`}>
        <div className="integration-tools-head">
          {hasTools ? (
            <button
              type="button"
              className="integration-tools-toggle"
              onClick={() => setToolsOpen((previous) => !previous)}
              aria-expanded={toolsOpen}
              aria-controls={toolsListId}
            >
              <span className="integration-tools-title">
                <span className="integration-label">{toolsTitle}</span>
                <span className="integration-tools-hint">
                  {toolsOpen ? "إخفاء الأدوات" : "عرض الأدوات"}
                </span>
              </span>
              <span className="integration-tools-chevron" aria-hidden="true">
                <ChevronDown size={16} />
              </span>
            </button>
          ) : (
            <span className="integration-label">{toolsTitle}</span>
          )}
          {integration.last_tested_at && (
            <span className="integration-tested-at" title={formatDateTime(integration.last_tested_at)}>
              <Clock size={12} /> آخر اختبار {relativeTime(integration.last_tested_at)}
            </span>
          )}
        </div>
        {hasTools ? (
          toolsOpen && (
            <ul id={toolsListId} className="integration-tool-list">
              {integration.tools.map((tool) => (
                <li key={tool.runtime_name} className="integration-tool-row">
                  <div className="integration-tool-main">
                    <strong>{tool.name}</strong>
                    <code dir="ltr">{tool.runtime_name}</code>
                  </div>
                  <p>{tool.description || "دون وصف من الخدمة الخارجية."}</p>
                  <span className={`integration-tool-flag ${tool.requires_approval ? "is-approval" : ""}`}>
                    {tool.requires_approval ? (
                      <>
                        <ShieldCheck size={12} /> بموافقة بشرية قبل كل استدعاء
                      </>
                    ) : (
                      <>
                        <PlugZap size={12} /> تنفيذ مباشر
                      </>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )
        ) : (
          <p className="integration-no-tools">
            {isMcp
              ? "لم تُكتشف أدوات من هذا الخادم بعد. اضغط «اختبار الاتصال» ليتم استدعاء tools/list وتسجيل الأدوات تلقائياً."
              : "أضف إعدادات أداة REST ثم احفظ التعديلات."}
          </p>
        )}
      </div>

      {error && (
        <p className="integration-error" role="alert">
          <AlertTriangle size={15} /> {error}
        </p>
      )}

      {testResult && (
        <div
          className={`provider-test-result ${testResult.ok ? "is-ok" : "is-fail"}`}
          role="status"
        >
          <span className="provider-test-line">
            {testResult.ok ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
            <span>{testResult.message}</span>
          </span>
          {testResult.ok && (
            <small>
              {testResult.latency_ms > 0
                ? `زمن الاستجابة: ${formatNumber(testResult.latency_ms)} مللي ثانية · `
                : ""}
              عدد الأدوات: {formatNumber(testResult.tools_count)}
            </small>
          )}
        </div>
      )}

      {confirmDelete && (
        <div className="provider-confirm" role="alert">
          <p>
            سيُحذف التكامل «{integration.name}» نهائياً مع رمز المصادقة المحفوظ، وتُزال أدواته من
            قوائم كل الوكلاء. التنفيذات السابقة التي استخدمته تبقى محفوظة في سجل التنفيذ.
          </p>
          <div className="provider-confirm-actions">
            <button
              type="button"
              className="btn btn-danger btn-small"
              onClick={() => void remove()}
              disabled={deleting}
            >
              {deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
              تأكيد الحذف
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => setConfirmDelete(false)}
              disabled={deleting}
            >
              إلغاء
            </button>
          </div>
        </div>
      )}

      <div className="integration-actions">
        {isOAuth && !oauthPending && (
          integration.oauth_connected ? (
            <>
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => void startOAuth()}
                disabled={busy}
              >
                {oauthBusy ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}
                إعادة ربط الحساب
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-small oauth-disconnect-btn"
                onClick={() => void disconnectOAuth()}
                disabled={busy}
              >
                {oauthBusy ? <Loader2 size={14} className="spin" /> : <Unlink size={14} />}
                فصل الحساب
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void startOAuth()}
              disabled={busy}
            >
              {oauthBusy ? <Loader2 size={14} className="spin" /> : <LogIn size={14} />}
              ربط الحساب عبر المتصفح
            </button>
          )
        )}
        <button
          type="button"
          className="btn btn-primary btn-small"
          onClick={() => void test()}
          disabled={busy || oauthPending || (isOAuth && !integration.oauth_connected)}
          title={
            isOAuth && !integration.oauth_connected
              ? "اربط حساب OAuth أولاً قبل اختبار الاتصال"
              : undefined
          }
        >
          {testing ? <Loader2 size={14} className="spin" /> : <PlugZap size={14} />}
          اختبار الاتصال
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-small"
          onClick={() => void toggle()}
          disabled={busy || deleting}
        >
          {toggling ? <Loader2 size={14} className="spin" /> : <Power size={14} />}
          {integration.enabled ? "تعطيل" : "تفعيل"}
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-small"
          onClick={() => onEdit(integration)}
          disabled={busy || deleting}
        >
          <Pencil size={14} />
          تعديل الإعدادات
        </button>
        {!confirmDelete && (
          <button
            type="button"
            className="btn btn-danger btn-small"
            onClick={() => setConfirmDelete(true)}
            disabled={busy}
          >
            <Trash2 size={14} />
            حذف
          </button>
        )}
      </div>
    </article>
  );
}

// ------------------------------ نافذة الإضافة والتعديل ------------------------------

function IntegrationModal({
  open,
  integration,
  initialKind,
  onClose,
  onSaved,
  notify,
}: {
  open: boolean;
  integration: Integration | null;
  initialKind: IntegrationKind;
  onClose: () => void;
  onSaved: (saved: Integration, mode: "create" | "edit") => void | Promise<void>;
  notify: Notify;
}) {
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [showSecret, setShowSecret] = useState(false);
  const [showOauthSecret, setShowOauthSecret] = useState(false);
  const isEdit = Boolean(integration);

  useEffect(() => {
    if (!open) return;
    if (integration) {
      setForm(formFromIntegration(integration));
    } else {
      setForm({ ...EMPTY_FORM, kind: initialKind });
    }
    setError("");
    setSaving(false);
    setShowSecret(false);
    setShowOauthSecret(false);
  }, [open, integration, initialKind]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !saving) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.body.classList.add("modal-open");
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.classList.remove("modal-open");
    };
  }, [open, saving, onClose]);

  if (!open) return null;

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
    setError("");
  };

  const selectKind = (kind: IntegrationKind) => {
    if (isEdit || form.kind === kind) return;
    setForm((previous) => ({
      ...previous,
      kind,
      endpoint: "",
      auth_type: "none",
      auth_header: "X-API-Key",
      auth_secret: "",
      oauth_client_id: "",
      oauth_client_secret: "",
      headersText: "",
      rest_method: kind === "rest" ? "POST" : "GET",
      tool_name: "",
      tool_description: "",
      input_schema: EMPTY_SCHEMA_TEXT,
      approval_required: true,
      clearSecret: false,
      clearOauthSecret: false,
    }));
    setError("");
  };

  const submit = async () => {
    const name = form.name.trim();
    const endpoint = form.endpoint.trim();
    if (name.length < 2) {
      setError("اسم التكامل مطلوب، ويجب ألا يقل عن حرفين.");
      return;
    }
    if (!endpoint) {
      setError("أدخل عنوان الخدمة الخارجية.");
      return;
    }
    if (form.kind === "rest") {
      if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/.test(form.tool_name.trim())) {
        setError(
          "اسم أداة REST مطلوب ويجب أن يبدأ بحرف أو رقم، ويحتوي أحرفاً لاتينية وأرقاماً و«_» أو «-» فقط (حتى 40 خانة).",
        );
        return;
      }
      if (form.tool_description.trim().length < 4) {
        setError("أدخل وصفاً قصيراً لأداة REST (4 أحرف على الأقل) ليفهم النموذج وظيفتها.");
        return;
      }
    }

    let headers: Record<string, string>;
    try {
      headers = parseHeaders(form.headersText);
    } catch (err) {
      setError(err instanceof Error ? err.message : "صيغة الترويسات المخصصة غير صالحة.");
      return;
    }

    let inputSchema: Record<string, unknown> | null = null;
    if (form.kind === "rest") {
      const parsed = parseSchemaInput(form.input_schema);
      if (parsed.error) {
        setError(parsed.error);
        return;
      }
      inputSchema = parsed.value;
    }

    const secret = form.auth_secret.trim();
    const keepsExistingSecret =
      isEdit &&
      Boolean(integration?.has_auth_secret) &&
      form.auth_type === integration?.auth_type &&
      !form.clearSecret;
    if (form.auth_type !== "none" && form.auth_type !== "oauth") {
      if (!secret && !keepsExistingSecret) {
        setError(
          form.auth_type === "header"
            ? "أدخل قيمة ترويسة المصادقة أو اختر «دون مصادقة»."
            : "أدخل رمز المصادقة (Bearer Token) أو اختر «دون مصادقة».",
        );
        return;
      }
      if (secret && secret.length < 4) {
        setError("قيمة المصادقة قصيرة جداً. تأكد من نسخها كاملة.");
        return;
      }
      if (secret && /\s/.test(secret)) {
        setError("قيمة المصادقة يجب ألا تحتوي على مسافات أو أسطر جديدة.");
        return;
      }
    }

    const oauthClientId = form.oauth_client_id.trim();
    const oauthClientSecret = form.oauth_client_secret.trim();
    if (form.auth_type === "oauth") {
      if (form.kind !== "mcp") {
        setError("مصادقة OAuth عبر المتصفح متاحة لتكاملات MCP فقط.");
        return;
      }
      if (/\s/.test(oauthClientId)) {
        setError(
          "OAuth Client ID يجب ألا يحتوي على مسافات أو أسطر جديدة؛ انسخه كاملاً من مزوّد الخدمة.",
        );
        return;
      }
      if (oauthClientSecret && !oauthClientId) {
        setError(
          "أدخل OAuth Client ID مع Client Secret، أو اترك الحقلين فارغين ليُسجَّل العميل تلقائياً (DCR).",
        );
        return;
      }
      if (oauthClientSecret && /\s/.test(oauthClientSecret)) {
        setError("OAuth Client Secret يجب ألا يحتوي على مسافات أو أسطر جديدة.");
        return;
      }
      if (oauthClientSecret && oauthClientSecret.length < 4) {
        setError("قيمة OAuth Client Secret قصيرة جداً. تأكد من نسخها كاملة.");
        return;
      }
    }

    setSaving(true);
    setError("");
    try {
      const basePayload: IntegrationPayload = {
        name,
        description: form.description.trim(),
        kind: form.kind,
        endpoint,
        auth_type: form.auth_type,
        auth_header:
          form.auth_type === "header" ? form.auth_header.trim() || "X-API-Key" : "",
        headers,
        approval_required: form.approval_required,
        enabled: form.enabled,
      };
      if (secret && form.auth_type !== "oauth") basePayload.auth_secret = secret;
      if (form.auth_type === "oauth") {
        basePayload.oauth_client_id = oauthClientId;
        if (oauthClientSecret) basePayload.oauth_client_secret = oauthClientSecret;
      }
      if (form.kind === "rest") {
        basePayload.rest_method = form.rest_method;
        basePayload.tool_name = form.tool_name.trim();
        basePayload.tool_description = form.tool_description.trim();
        basePayload.input_schema = inputSchema;
      }

      let saved: Integration;
      if (integration) {
        const { kind: _kind, ...updatePayload } = basePayload;
        void _kind;
        const changes: IntegrationUpdatePayload = updatePayload;
        if (form.clearSecret && form.auth_type !== "oauth") changes.clear_auth_secret = true;
        if (form.auth_type === "oauth" && form.clearOauthSecret) {
          changes.clear_oauth_client_secret = true;
        }
        saved = await api.updateIntegration(integration.id, changes);
      } else {
        saved = await api.createIntegration(basePayload);
      }
      onSaved(saved, integration ? "edit" : "create");
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : "تعذّر حفظ التكامل. تحقق من الإعدادات والاتصال ثم أعد المحاولة.";
      setError(message);
    } finally {
      setSaving(false);
    }
  };

  const oauthClientIdDraft = form.oauth_client_id.trim();
  const keepsSavedSecret =
    isEdit &&
    Boolean(integration?.has_auth_secret) &&
    form.auth_type === integration?.auth_type &&
    !form.clearSecret;
  const secretPlaceholder = keepsSavedSecret
    ? "اتركه فارغاً للإبقاء على الرمز المحفوظ"
    : form.auth_type === "header"
      ? "قيمة الترويسة السرية"
      : "رمز Bearer Token";

  return (
    <div
      className="modal-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div
        className="modal agent-modal integration-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="integration-modal-title"
      >
        <div className="modal-head">
          <div className="modal-head-title">
            <span className="modal-icon integration-modal-icon">
              <Plug size={19} />
            </span>
            <div>
              <h2 id="integration-modal-title">
                {isEdit ? "تعديل إعدادات التكامل" : "ربط تكامل خارجي جديد"}
              </h2>
              <p>
                أدخل عنوان الخدمة ومصادقتها، وحدّد إن كانت أدواتها تتطلب موافقتك قبل كل تنفيذ حساس.
              </p>
            </div>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            disabled={saving}
            aria-label="إغلاق النافذة"
          >
            <X size={19} />
          </button>
        </div>

        <div className="modal-body">
          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">1</span>
              <div>
                <h3>نوع التكامل وهويته</h3>
                <p>اختر طريقة الربط ثم سمِّ التكامل وصف وظيفته بإيجاز.</p>
              </div>
            </div>
            <div className="kind-options" role="radiogroup" aria-label="نوع التكامل">
              <button
                type="button"
                role="radio"
                aria-checked={form.kind === "mcp"}
                className={`kind-option ${form.kind === "mcp" ? "is-active" : ""}`}
                onClick={() => selectKind("mcp")}
                disabled={isEdit}
                title={isEdit ? "لا يمكن تغيير نوع التكامل بعد إنشائه" : "خادم MCP عبر Streamable HTTP"}
              >
                <span className="kind-option-icon">
                  <Plug size={20} />
                </span>
                <span>
                  <strong>خادم MCP</strong>
                  <small>
                    بروتوكول سياق النماذج (Model Context Protocol) عبر Streamable HTTP؛ تُكتشف
                    أدوات الخادم تلقائياً بعد اختبار الاتصال.
                  </small>
                </span>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={form.kind === "rest"}
                className={`kind-option ${form.kind === "rest" ? "is-active" : ""}`}
                onClick={() => selectKind("rest")}
                disabled={isEdit}
                title={isEdit ? "لا يمكن تغيير نوع التكامل بعد إنشائه" : "واجهة REST واحدة بمخطط مدخلات"}
              >
                <span className="kind-option-icon">
                  <Globe size={20} />
                </span>
                <span>
                  <strong>واجهة REST</strong>
                  <small>
                    أداة واحدة بعنوان وطريقة HTTP ومخطط JSON Schema واضح للمدخلات؛ مناسبة
                    لإنشاء الطلبات أو تحديث البيانات أو حذفها.
                  </small>
                </span>
              </button>
            </div>
            {isEdit && (
              <p className="field-hint">
                لا يمكن تغيير نوع التكامل بعد إنشائه حفاظاً على أدوات الوكلاء؛ أنشئ تكاملاً جديداً
                إن أردت نوعاً آخر.
              </p>
            )}
            <div className="field-grid">
              <div className="field">
                <label htmlFor="integration-name">اسم التكامل</label>
                <input
                  id="integration-name"
                  className="text-input"
                  value={form.name}
                  onChange={(event) => update("name", event.target.value)}
                  placeholder="مثال: نظام الفوترة أو خادم العملاء"
                  maxLength={80}
                  autoFocus
                />
                <span className="field-hint">{form.name.length}/80</span>
              </div>
              <div className="field">
                <label htmlFor="integration-description">الوصف (اختياري)</label>
                <input
                  id="integration-description"
                  className="text-input"
                  value={form.description}
                  onChange={(event) => update("description", event.target.value)}
                  placeholder="ماذا تقدّم هذه الخدمة الخارجية؟"
                  maxLength={400}
                />
              </div>
            </div>
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">2</span>
              <div>
                <h3>الاتصال والمصادقة</h3>
                <p>عنوان الخدمة وطريقة التحقق من الهوية. تُحفظ الأسرار محلياً ولا تُعرض كاملة.</p>
              </div>
            </div>
            <div className="field">
              <label htmlFor="integration-endpoint">
                {form.kind === "mcp" ? "عنوان خادم MCP" : "عنوان خدمة REST"}
              </label>
              <input
                id="integration-endpoint"
                className="text-input"
                dir="ltr"
                value={form.endpoint}
                onChange={(event) => update("endpoint", event.target.value)}
                placeholder={
                  form.kind === "mcp"
                    ? "https://mcp.example.com/mcp"
                    : "https://api.example.com/customers/{customer}/charges"
                }
                autoComplete="off"
                spellCheck={false}
              />
              <span className="field-hint">
                {form.kind === "mcp"
                  ? "عنوان كامل يبدأ بـ https:// أو http:// دون معاملات استعلام أو اسم مستخدم أو كلمة مرور."
                  : "يمكن تضمين معاملات المسار بين أقواس مثل {customer} لتُستبدل من وسائط الأداة. لا تضع مفاتيح أو أسراراً في العنوان."}
              </span>
            </div>

            <div className="field-grid two">
              <div className="field">
                <label htmlFor="integration-auth-type">طريقة المصادقة</label>
                <select
                  id="integration-auth-type"
                  className="select-input"
                  value={form.auth_type}
                  onChange={(event) => update("auth_type", event.target.value as IntegrationAuthType)}
                >
                  <option value="none">دون مصادقة</option>
                  <option value="bearer">رمز Bearer (ترويسة Authorization)</option>
                  <option value="header">ترويسة مخصصة (مثل X-API-Key)</option>
                  {form.kind === "mcp" && (
                    <option value="oauth">OAuth عبر المتصفح (ربط حساب MCP)</option>
                  )}
                </select>
                {form.auth_type === "oauth" && (
                  <span className="field-hint">
                    تسجيل الدخول يتم في المتصفح ولا يُحفظ أي رمز وصول يدوياً في النموذج.
                  </span>
                )}
              </div>
              {form.auth_type === "header" && (
                <div className="field">
                  <label htmlFor="integration-auth-header">اسم ترويسة المصادقة</label>
                  <input
                    id="integration-auth-header"
                    className="text-input"
                    dir="ltr"
                    value={form.auth_header}
                    onChange={(event) => update("auth_header", event.target.value)}
                    placeholder="X-API-Key"
                    maxLength={80}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </div>
              )}
            </div>

            {form.auth_type !== "none" && form.auth_type !== "oauth" && (
              <div className="field">
                <label htmlFor="integration-auth-secret">قيمة المصادقة السرية</label>
                <div className="secret-input">
                  <input
                    id="integration-auth-secret"
                    className="text-input"
                    type={showSecret ? "text" : "password"}
                    dir="ltr"
                    value={form.auth_secret}
                    onChange={(event) => update("auth_secret", event.target.value)}
                    placeholder={secretPlaceholder}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <button
                    type="button"
                    className="icon-btn secret-toggle"
                    onClick={() => setShowSecret((value) => !value)}
                    aria-label={showSecret ? "إخفاء قيمة المصادقة" : "إظهار قيمة المصادقة"}
                  >
                    {showSecret ? <EyeOff size={17} /> : <Eye size={17} />}
                  </button>
                </div>
                <span className="field-hint">
                  {keepsSavedSecret
                    ? `الرمز الحالي محفوظ محلياً (${integration?.auth_secret_masked})؛ أدخل قيمة جديدة فقط لاستبداله.`
                    : "يُحفظ الرمز في قاعدة SQLite المحلية ولا يُعاد كاملاً بعد الحفظ؛ تظهر آخر أربعة أحرف فقط."}
                </span>
              </div>
            )}

            {isEdit &&
              integration?.has_auth_secret &&
              form.auth_type !== "none" &&
              form.auth_type !== "oauth" && (
                <label className="integration-check">
                  <input
                    type="checkbox"
                    checked={form.clearSecret}
                    onChange={(event) => update("clearSecret", event.target.checked)}
                  />
                  <span>
                    مسح رمز المصادقة المحفوظ نهائياً
                    {form.clearSecret && (
                      <small> يتطلب إدخال رمز جديد أو اختيار «دون مصادقة» قبل الحفظ.</small>
                    )}
                  </span>
                </label>
              )}

            {form.auth_type === "oauth" && (
              <div className="oauth-config">
                <div className="provider-note oauth-help">
                  <Info size={16} />
                  <div>
                    <p>
                      إذا كان خادم MCP يدعم التسجيل الديناميكي لعملاء OAuth (DCR) فاترك
                      حقلي Client ID وClient Secret فارغين؛ يسجّل «وكيل» عميلاً تلقائياً
                      ويبدأ تسجيل الدخول في المتصفح بأمان عبر PKCE.
                    </p>
                    <small>
                      لمزوّدي خدمات مثل Google Drive (لا يدعم DCR): أنشئ عميل OAuth من
                      نوع «تطبيق سطح مكتب — Desktop app» في لوحة تحكم المزوّد (مثلاً Google
                      Cloud مع تفعيل Google Drive API)، ثم انسخ OAuth Client ID وClient
                      Secret إلى الحقلين أدناه. لا تحتاج إلى تسجيل عنوان إعادة توجيه
                      يدوياً؛ يستخدم «وكيل» مؤقتاً العنوان المحلي
                      <code dir="ltr"> http://127.0.0.1:&lt;port&gt;/callback</code>.
                    </small>
                  </div>
                </div>
                <div className="field-grid two">
                  <div className="field">
                    <label htmlFor="integration-oauth-client-id">
                      OAuth Client ID (اختياري)
                    </label>
                    <input
                      id="integration-oauth-client-id"
                      className="text-input"
                      dir="ltr"
                      value={form.oauth_client_id}
                      onChange={(event) => update("oauth_client_id", event.target.value)}
                      placeholder="اتركه فارغاً للتسجيل التلقائي DCR"
                      maxLength={512}
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <span className="field-hint">
                      يُحفظ محلياً في قاعدة SQLite ولا يُعرض في أي مكان عام.
                    </span>
                  </div>
                  <div className="field">
                    <label htmlFor="integration-oauth-client-secret">
                      OAuth Client Secret (اختياري)
                    </label>
                    <div className="secret-input">
                      <input
                        id="integration-oauth-client-secret"
                        className="text-input"
                        type={showOauthSecret ? "text" : "password"}
                        dir="ltr"
                        value={form.oauth_client_secret}
                        onChange={(event) =>
                          update("oauth_client_secret", event.target.value)
                        }
                        placeholder={
                          isEdit &&
                          integration?.oauth_has_client_secret &&
                          integration.oauth_client_id === oauthClientIdDraft
                            ? "اتركه فارغاً للإبقاء على السر المحفوظ"
                            : "قيمة Client Secret إن تطلبها المزوّد"
                        }
                        maxLength={2048}
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <button
                        type="button"
                        className="icon-btn secret-toggle"
                        onClick={() => setShowOauthSecret((value) => !value)}
                        aria-label={
                          showOauthSecret
                            ? "إخفاء OAuth Client Secret"
                            : "إظهار OAuth Client Secret"
                        }
                      >
                        {showOauthSecret ? <EyeOff size={17} /> : <Eye size={17} />}
                      </button>
                    </div>
                    <span className="field-hint">
                      {isEdit && integration?.oauth_has_client_secret
                        ? "Client Secret الحالي محفوظ ومقنّع؛ أدخل قيمة جديدة فقط لاستبداله."
                        : "يُحفظ محلياً في قاعدة SQLite ولا يُعاد كاملاً بعد الحفظ."}
                    </span>
                  </div>
                </div>
                {isEdit && integration?.oauth_has_client_secret && (
                  <label className="integration-check">
                    <input
                      type="checkbox"
                      checked={form.clearOauthSecret}
                      onChange={(event) => update("clearOauthSecret", event.target.checked)}
                    />
                    <span>
                      مسح OAuth Client Secret المحفوظ
                      <small>
                        {" "}
                        يؤدي مسح بيانات العميل أو تغييرها أو تغيير عنوان الخادم إلى فصل
                        الحساب الحالي ومسح رموزه المحلية.
                      </small>
                    </span>
                  </label>
                )}
                {isEdit && integration?.oauth_connected && (
                  <p className="field-hint">
                    الحساب مرتبط حالياً عبر OAuth. تعديل Client ID/Secret أو عنوان الخادم
                    يفصل الحساب ويطلب إعادة الربط من بطاقة التكامل بعد الحفظ.
                  </p>
                )}
              </div>
            )}

            <div className="field">
              <label htmlFor="integration-headers">ترويسات HTTP إضافية (اختياري)</label>
              <textarea
                id="integration-headers"
                className="text-area"
                dir="ltr"
                rows={2}
                value={form.headersText}
                onChange={(event) => update("headersText", event.target.value)}
                placeholder={"X-Tenant: acme\nAccept-Language: ar"}
                spellCheck={false}
              />
              <span className="field-hint">
                سطر لكل ترويسة بصيغة <code dir="ltr">Name: Value</code>. لا تضع الأسرار هنا؛
                استخدم حقول المصادقة أعلاه. تُرفض الترويسات المحجوزة التي يضبطها العميل تلقائياً.
              </span>
            </div>
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">3</span>
              <div>
                <h3>{form.kind === "rest" ? "إعداد أداة REST" : "أدوات خادم MCP"}</h3>
                <p>
                  {form.kind === "rest"
                    ? "حدّد كيف يستدعي الوكيل هذه الواجهة وما الحقول التي تقبلها."
                    : "تُكتشف الأدوات تلقائياً من الخادم عبر tools/list بعد حفظ التكامل واختبار الاتصال."}
                </p>
              </div>
            </div>

            {form.kind === "rest" ? (
              <>
                <div className="field-grid two">
                  <div className="field">
                    <label htmlFor="integration-method">طريقة HTTP</label>
                    <select
                      id="integration-method"
                      className="select-input"
                      value={form.rest_method}
                      onChange={(event) => update("rest_method", event.target.value)}
                    >
                      {REST_METHODS.map((method) => (
                        <option key={method} value={method}>
                          {method}
                        </option>
                      ))}
                    </select>
                    <span className="field-hint">
                      GET وDELETE يرسلان الوسائط المتبقية كمعاملات استعلام؛ POST وPUT وPATCH
                      يرسلانها كجسم JSON.
                    </span>
                  </div>
                  <div className="field">
                    <label htmlFor="integration-tool-name">اسم أداة REST</label>
                    <input
                      id="integration-tool-name"
                      className="text-input"
                      dir="ltr"
                      value={form.tool_name}
                      onChange={(event) => update("tool_name", event.target.value)}
                      placeholder="create_charge"
                      maxLength={40}
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <span className="field-hint">
                      أحرف لاتينية وأرقام و«_» أو «-» فقط، دون مسافات. يظهر للنموذج باسم يمزجه
                      «وكيل» مع معرّف التكامل.
                    </span>
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="integration-tool-description">وصف الأداة للنموذج</label>
                  <input
                    id="integration-tool-description"
                    className="text-input"
                    value={form.tool_description}
                    onChange={(event) => update("tool_description", event.target.value)}
                    placeholder="مثال: ينشئ دفعة مالية جديدة لعميل محدد لدى خدمة الفوترة."
                    maxLength={600}
                  />
                </div>
                <div className="field">
                  <label htmlFor="integration-schema">مخطط المدخلات (JSON Schema)</label>
                  <textarea
                    id="integration-schema"
                    className="text-area integration-schema-input"
                    dir="ltr"
                    rows={7}
                    value={form.input_schema}
                    onChange={(event) => update("input_schema", event.target.value)}
                    placeholder={EMPTY_SCHEMA_TEXT}
                    spellCheck={false}
                  />
                  <span className="field-hint">
                    كائن JSON من النوع object يحدد الحقول وأنواعها وحدودها والحقول الإلزامية. يتحقق
                    المحرّك من الوسائط وفق هذا المخطط قبل إرسال الطلب، ويُرسل كل حقل غير مستخدم في
                    المسار ضمن الاستعلام أو الجسم.
                  </span>
                </div>
              </>
            ) : (
              <div className="provider-note">
                <Info size={16} />
                <div>
                  <p>
                    أدوات MCP تُسجَّل بأسمائها الأصلية كما يعلنها الخادم، وتُعرض داخل «وكيل» بأسماء
                    تشغيل مثل <code dir="ltr">ext_&lt;id&gt;_&lt;tool&gt;</code>.
                  </p>
                  <small>
                    احفظ التكامل أولاً، ثم اضغط «اختبار الاتصال» في بطاقته ليتم تهيئة الجلسة
                    واستدعاء tools/list وتسجيل الأدوات في كتالوج الأدوات وصفحة الوكلاء. إذا
                    اخترت «OAuth عبر المتصفح» فابدأ الربط من بطاقة التكامل بعد الحفظ لتسجيل
                    الدخول وتفعيل الأدوات تلقائياً.
                  </small>
                </div>
              </div>
            )}
          </section>

          <section className="form-section">
            <div className="form-section-head">
              <span className="form-step">4</span>
              <div>
                <h3>الموافقة والتفعيل</h3>
                <p>تحكّم في طلب الموافقة البشرية وإتاحة أدوات التكامل للوكلاء.</p>
              </div>
            </div>

            <div className="switch-row">
              <div>
                <strong>طلب موافقة بشرية قبل كل استدعاء</strong>
                <p>
                  عند التفعيل يتوقف تنفيذ المهمة قبل استدعاء أي أداة من هذا التكامل ويُحفظ أثرها،
                  ثم يستأنف بعد موافقتك أو رفضك من المحادثة أو سجل التنفيذ. يُنصح بإبقائه مفعّلاً
                  للعمليات التي تُنشئ بيانات أو تعدّلها أو تحذفها.
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={form.approval_required}
                aria-label="طلب موافقة بشرية قبل كل استدعاء"
                className={`switch ${form.approval_required ? "is-on" : ""}`}
                onClick={() => update("approval_required", !form.approval_required)}
              >
                <span />
              </button>
            </div>

            <div className="switch-row">
              <div>
                <strong>تفعيل التكامل</strong>
                <p>
                  عند التعطيل تختفي أدوات التكامل من كتالوج الأدوات ولا يستطيع الوكلاء استدعاءها،
                  وتبقى الإعدادات والأسرار المحفوظة كما هي.
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={form.enabled}
                aria-label="تفعيل التكامل"
                className={`switch ${form.enabled ? "is-on" : ""}`}
                onClick={() => update("enabled", !form.enabled)}
              >
                <span />
              </button>
            </div>
          </section>
        </div>

        <div className="modal-foot">
          {error && (
            <p className="form-error" role="alert">
              <AlertTriangle size={14} /> {error}
            </p>
          )}
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
              إلغاء
            </button>
            <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={saving}>
              {saving ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
              {isEdit ? "حفظ التعديلات" : "إضافة التكامل"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ------------------------------ الصفحة ------------------------------

export function IntegrationsPage({
  integrations,
  onRefresh,
  onManageAgents,
  notify,
}: IntegrationsPageProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Integration | null>(null);
  const [initialKind, setInitialKind] = useState<IntegrationKind>("mcp");
  const [refreshing, setRefreshing] = useState(false);

  const enabledCount = integrations.filter((item) => item.enabled).length;
  const connectedCount = integrations.filter(
    (item) => item.enabled && item.last_status === "connected",
  ).length;
  const toolsCount = integrations.reduce((total, item) => total + item.tools_count, 0);

  const openCreate = (kind: IntegrationKind) => {
    setEditing(null);
    setInitialKind(kind);
    setModalOpen(true);
  };

  const openEdit = (integration: Integration) => {
    setEditing(integration);
    setModalOpen(true);
  };

  const handleSaved = async (saved: Integration, mode: "create" | "edit") => {
    setModalOpen(false);
    await onRefresh();
    if (mode === "create") {
      notify(
        saved.kind === "mcp"
          ? saved.auth_type === "oauth"
            ? `أُضيف التكامل «${saved.name}». اضغط «ربط الحساب عبر المتصفح» في بطاقته لتسجيل الدخول وتفعيل الأدوات.`
            : `أُضيف التكامل «${saved.name}». اضغط «اختبار الاتصال» لاكتشاف أدوات خادم MCP.`
          : `أُضيف تكامل REST «${saved.name}» وأصبحت أداته متاحة في سجل الأدوات.`,
        "success",
      );
    } else {
      notify(`حُدِّثت إعدادات التكامل «${saved.name}».`, "success");
    }
  };

  const refresh = async () => {
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">المرحلة الثالثة — التكاملات الخارجية</span>
            <h1>التكاملات</h1>
            <p>
              اربط «وكيل» بأدوات خارجية عبر خوادم MCP أو واجهات REST. تُسجَّل الأدوات المكتشفة في
              كتالوج الأدوات ويمكن تركيبها على الوكلاء، بينما تتوقف العمليات الحساسة قبل تنفيذها
              لطلب موافقتك البشرية.
            </p>
          </div>
          <div className="page-actions">
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => void refresh()}
              disabled={refreshing}
            >
              <RefreshCw size={15} className={refreshing ? "spin" : ""} />
              تحديث
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={onManageAgents}
            >
              <Bot size={15} /> إدارة الوكلاء
            </button>
            <button type="button" className="btn btn-primary btn-small" onClick={() => openCreate("mcp")}>
              <Plus size={16} /> ربط تكامل جديد
            </button>
          </div>
        </header>

        <div className="agents-summary">
          <span className="summary-chip">
            <Plug size={15} /> التكاملات المسجّلة: {formatNumber(integrations.length)}
          </span>
          <span className="summary-chip">
            <Power size={15} /> المفعّلة: {formatNumber(enabledCount)}
          </span>
          <span className={`summary-chip ${connectedCount > 0 ? "" : "is-muted"}`}>
            <CheckCircle2 size={15} /> المتصلة: {formatNumber(connectedCount)}
          </span>
          <span className="summary-chip">
            <Sparkles size={15} /> الأدوات الخارجية: {formatNumber(toolsCount)}
          </span>
          <span className="summary-chip is-muted">
            <ShieldCheck size={15} /> الأسرار محفوظة محلياً ومقنّعة
          </span>
        </div>

        <div className="skill-steps provider-guide">
          {GUIDE_STEPS.map((step) => {
            const Icon = step.icon;
            return (
              <div key={step.title} className="skill-step-card">
                <span className="skill-step-icon">
                  <Icon size={18} />
                </span>
                <div>
                  <h3>{step.title}</h3>
                  <p>{step.text}</p>
                </div>
              </div>
            );
          })}
        </div>

        {integrations.length === 0 ? (
          <div className="empty-panel integration-empty">
            <span className="empty-panel-icon">
              <Plug size={28} />
            </span>
            <h2>لا توجد تكاملات خارجية بعد</h2>
            <p>
              ابدأ بربط خادم MCP لاكتشاف أدواته تلقائياً، أو أضف واجهة REST بمخطط مدخلات واضح.
              ستظهر الأدوات فوراً في صفحة «الأدوات» ويمكنك تركيبها على وكلائك من صفحة «الوكلاء».
            </p>
            <div className="integration-empty-actions">
              <button type="button" className="btn btn-primary" onClick={() => openCreate("mcp")}>
                <Plug size={16} /> إضافة خادم MCP
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => openCreate("rest")}>
                <Globe size={16} /> إضافة واجهة REST
              </button>
            </div>
          </div>
        ) : (
          <div className="integrations-grid">
            {integrations.map((integration) => (
              <IntegrationCard
                key={integration.id}
                integration={integration}
                onEdit={openEdit}
                onChanged={onRefresh}
                notify={notify}
              />
            ))}
          </div>
        )}
      </div>

      <IntegrationModal
        open={modalOpen}
        integration={editing}
        initialKind={initialKind}
        onClose={() => setModalOpen(false)}
        onSaved={handleSaved}
        notify={notify}
      />
    </div>
  );
}
