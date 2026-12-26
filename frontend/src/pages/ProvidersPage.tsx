import { useEffect, useState, type CSSProperties } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cloud,
  Eye,
  EyeOff,
  Gauge,
  KeyRound,
  Loader2,
  PlugZap,
  Save,
  Server,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import type {
  AgentColor,
  Provider,
  ProviderSettingsPayload,
  ProviderTestResult,
} from "../types";
import { api, ApiError } from "../lib/api";
import { agentColorVars, formatNumber } from "../lib/format";

interface ProvidersPageProps {
  providers: Provider[];
  onProviderUpdated: (provider: Provider) => void;
  onManageAgents: () => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

const GUIDE_STEPS = [
  {
    icon: ShieldCheck,
    title: "المفاتيح تبقى محلية",
    text: "كل مفتاح تدخله يُحفظ في قاعدة بيانات SQLite المحلية، ولا يُعاد كاملاً إلى المتصفح؛ تظهر آخر أربعة أحرف فقط للتحقق.",
  },
  {
    icon: KeyRound,
    title: "أولوية لما تدخله هنا",
    text: "إعدادات التطبيق تتقدّم على متغيرات البيئة الاختيارية. عند حذف مفتاح محفوظ يعود المزوّد إلى مفتاح الخادم إن وُجد أو يصبح غير مهيأ.",
  },
  {
    icon: PlugZap,
    title: "سحابي أو محلي",
    text: "أدخل مفاتيح OpenAI وDeepSeek وGrok وOpenRouter، أو وجّه Ollama / LM Studio إلى عنوان جهازك. قوائم النماذج المقترحة للاسترشاد فقط، ويمكنك إضافة أسماء أي نماذج تدعمها أو كتابتها مباشرة عند إنشاء الوكيل. زر اختبار الاتصال يتحقق فوراً ويستعرض النماذج المكتشفة.",
  },
  {
    icon: Gauge,
    title: "ترشيد استهلاك الرموز",
    text: "سقف إخراج تلقائي لكل استدعاء (4,096 رمزاً، و8,192 لنماذج الاستدلال) قابل للرفع أو الخفض لكل وكيل من إعداداته، مع تعليمات نظام مختصرة ومخرجات أدوات دون حقول مكررة وتنبيه إن وصل الرد للسقف.",
  },
];

function outputLimitSummary(provider: Provider): string {
  const limits = Array.from(
    new Set(Object.values(provider.output_limits ?? {}).filter((limit) => limit > 0)),
  ).sort((a, b) => a - b);
  if (limits.length === 0) return "";
  const min = limits[0];
  const max = limits[limits.length - 1];
  return min === max
    ? `${formatNumber(min)} رمز`
    : `${formatNumber(min)}–${formatNumber(max)} رمز حسب النموذج`;
}

function providerTone(provider: Provider): AgentColor {
  if (provider.id === "ollama") return "lime";
  if (provider.id === "openai") return "sky";
  if (provider.id === "deepseek") return "violet";
  if (provider.id === "grok") return "amber";
  return "teal";
}

const MAX_CUSTOM_MODELS = 64;

function parseModels(raw: string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  raw
    .split(/[\n,،]+/)
    .map((item) => item.trim())
    .forEach((item) => {
      if (item && !seen.has(item)) {
        seen.add(item);
        result.push(item);
      }
    });
  return result;
}

function providerIcon(provider: Provider) {
  if (provider.is_demo) return Sparkles;
  if (provider.id === "ollama") return Server;
  return Cloud;
}

function ProviderCard({
  provider,
  onProviderUpdated,
  notify,
}: {
  provider: Provider;
  onProviderUpdated: (provider: Provider) => void;
  notify: ProvidersPageProps["notify"];
}) {
  const isCloud = provider.requires_key;
  const isLocal = provider.id === "ollama";
  const isInteractive = !provider.is_demo;

  const [keyInput, setKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [baseUrl, setBaseUrl] = useState(provider.base_url);
  const [modelsText, setModelsText] = useState(provider.custom_models.join("\n"));
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [error, setError] = useState("");
  const [testResult, setTestResult] = useState<ProviderTestResult | null>(null);

  const savedModelsKey = provider.custom_models.join("\n");
  useEffect(() => {
    setBaseUrl(provider.base_url);
    setModelsText(savedModelsKey);
  }, [provider.id, provider.base_url, savedModelsKey]);

  useEffect(() => {
    if (!provider.saved_in_app) setConfirmRemove(false);
  }, [provider.saved_in_app]);

  const Icon = providerIcon(provider);
  const tone = agentColorVars(providerTone(provider));
  const style = {
    "--provider-color": tone.color,
    "--provider-soft": tone.soft,
  } as CSSProperties;
  const suggestedModels =
    provider.suggested_models && provider.suggested_models.length > 0
      ? provider.suggested_models
      : provider.models.filter((model) => !provider.custom_models.includes(model));

  if (!isInteractive) {
    return (
      <article className="provider-card is-wide is-demo" style={style}>
        <div className="provider-card-head">
          <span className="provider-card-icon">
            <Icon size={21} />
          </span>
          <div className="provider-card-title">
            <h2>{provider.title_ar}</h2>
            <p>{provider.description_ar}</p>
          </div>
          <span className="ready-pill is-ready">
            <i /> جاهز دائماً
          </span>
        </div>
        <div className="provider-models">
          <span className="provider-field-label">النماذج المتاحة</span>
          <div className="provider-model-chips">
            {provider.models.map((model) => (
              <code key={model} dir="ltr">
                {model}
              </code>
            ))}
          </div>
        </div>
        <p className="provider-demo-note">
          <ShieldCheck size={14} /> يعمل دون أي مفتاح أو اتصال خارجي — مثالي لتجربة المنصة
          واستدعاء الأدوات فعلياً قبل ربط مزوّد حقيقي.
        </p>
      </article>
    );
  }

  const dirtyModels =
    parseModels(modelsText).join(",") !== provider.custom_models.join(",");
  const dirtyBaseUrl =
    isLocal && baseUrl.trim().replace(/\/+$/, "") !== provider.base_url;
  const dirtyLocal = isLocal && (dirtyBaseUrl || dirtyModels);
  const hasUnsavedKey = isCloud && keyInput.trim().length > 0;
  const hasUnsaved = hasUnsavedKey || dirtyLocal || (isCloud && dirtyModels);

  const save = async () => {
    setError("");
    setTestResult(null);
    let payload: ProviderSettingsPayload;
    const cleanedModels = parseModels(modelsText);
    const enteredKey = keyInput.trim();
    if (isCloud) {
      if (!enteredKey && !provider.configured && cleanedModels.length === 0) {
        setError("أدخل مفتاح الواجهة البرمجية أولاً.");
        return;
      }
      if (!enteredKey && !dirtyModels) {
        setError(
          provider.configured
            ? "أدخل المفتاح الجديد أولاً أو عدّل النماذج المخصصة."
            : "أدخل مفتاح الواجهة البرمجية أولاً.",
        );
        return;
      }
      payload = { custom_models: cleanedModels };
      if (enteredKey) payload.api_key = enteredKey;
    } else {
      const url = baseUrl.trim();
      if (!url) {
        setError(
          "أدخل عنوان الخدمة المحلية، مثل http://localhost:11434/v1 لـ Ollama أو http://localhost:1234/v1 لـ LM Studio.",
        );
        return;
      }
      payload = { base_url: url, custom_models: cleanedModels };
    }

    setSaving(true);
    setConfirmRemove(false);
    try {
      const updated = await api.saveProvider(provider.id, payload);
      onProviderUpdated(updated);
      setKeyInput("");
      setShowKey(false);
      setError("");
      notify(
        isCloud
          ? enteredKey
            ? `تم حفظ مفتاح «${provider.title_ar}» وأصبح جاهزاً للاستخدام.`
            : `تم حفظ النماذج المخصصة لمزوّد «${provider.title_ar}».`
          : "تم حفظ إعدادات الاتصال المحلي (Ollama / LM Studio) وأصبحت جاهزة للاستخدام.",
        "success",
      );
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "تعذّر حفظ الإعدادات. حاول مرة أخرى.",
      );
    } finally {
      setSaving(false);
    }
  };

  const test = async () => {
    setError("");
    if (hasUnsaved) {
      setError("احفظ الإعدادات أو المفتاح الجديد أولاً ثم أعد اختبار الاتصال.");
      return;
    }
    setTesting(true);
    setTestResult(null);
    try {
      const result = await api.testProvider(provider.id);
      setTestResult(result);
    } catch (err) {
      setTestResult({
        ok: false,
        message:
          err instanceof ApiError
            ? err.message
            : "تعذّر اختبار الاتصال بالمزوّد. حاول مرة أخرى.",
        latency_ms: 0,
        available_models: [],
      });
    } finally {
      setTesting(false);
    }
  };

  const remove = async () => {
    setRemoving(true);
    setError("");
    setTestResult(null);
    try {
      const updated = await api.deleteProvider(provider.id);
      onProviderUpdated(updated);
      setConfirmRemove(false);
      setKeyInput("");
      setShowKey(false);
      notify(
        isCloud
          ? provider.custom_models.length > 0
            ? `أُزيل المفتاح المحفوظ والنماذج المخصصة لمزوّد «${provider.title_ar}».`
            : `أُزيل المفتاح المحفوظ لمزوّد «${provider.title_ar}».`
          : "أُعيدت إعدادات الاتصال المحلي إلى القيمة الافتراضية.",
        "success",
      );
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "تعذّر حذف الإعدادات المحفوظة. حاول مرة أخرى.",
      );
    } finally {
      setRemoving(false);
    }
  };

  const addDiscovered = () => {
    const discovered = testResult?.available_models ?? [];
    if (discovered.length === 0) return;
    const merged = Array.from(new Set([...parseModels(modelsText), ...discovered])).slice(
      0,
      MAX_CUSTOM_MODELS,
    );
    setModelsText(merged.join("\n"));
    setError("");
  };

  const tokenLimitSummary = outputLimitSummary(provider);
  const statusLabel = provider.is_demo
    ? "جاهز دائماً"
    : provider.configured
      ? isCloud
        ? "متصل"
        : "جاهز"
      : "يحتاج مفتاحاً";
  const statusClass = provider.configured ? "is-ready" : "is-warn";

  return (
    <article
      className={`provider-card ${provider.configured ? "is-ready" : "is-missing"} ${
        isLocal ? "is-wide" : ""
      }`}
      style={style}
    >
      <div className="provider-card-head">
        <span className="provider-card-icon">
          <Icon size={21} />
        </span>
        <div className="provider-card-title">
          <h2>{provider.title_ar}</h2>
          <p>{provider.description_ar}</p>
        </div>
        <span className={`ready-pill ${statusClass}`}>
          <i /> {statusLabel}
        </span>
      </div>

      <div className="provider-models">
        <span className="provider-field-label">
          {provider.is_demo ? "النماذج المتاحة" : "نماذج مقترحة (ليست قائمة حصرية)"}
        </span>
        <div className="provider-model-chips">
          {(provider.is_demo ? provider.models : suggestedModels).map((model) => (
            <code key={model} dir="ltr">
              {model}
            </code>
          ))}
        </div>
        {!provider.is_demo && provider.custom_models.length > 0 && (
          <>
            <span className="provider-field-label provider-custom-label">
              نماذجك المخصصة
            </span>
            <div className="provider-model-chips">
              {provider.custom_models.map((model) => (
                <code key={model} dir="ltr">
                  {model}
                </code>
              ))}
            </div>
          </>
        )}
      </div>

      {tokenLimitSummary && (
        <p className="provider-token-policy">
          <Gauge size={14} /> السقف التلقائي لرموز الإخراج لكل استدعاء: {tokenLimitSummary}،
          وقابل للرفع أو الخفض لكل وكيل من إعداداته.
        </p>
      )}

      {isCloud ? (
        <div className={`provider-key-state ${provider.configured ? "is-ready" : "is-missing"}`}>
          {provider.configured ? <ShieldCheck size={16} /> : <KeyRound size={16} />}
          <div>
            {provider.configured ? (
              provider.key_source === "app" ? (
                <p>
                  المفتاح محفوظ داخل التطبيق:{" "}
                  <code dir="ltr">{provider.key_masked || "مخصص"}</code>
                </p>
              ) : (
                <p>
                  المفتاح مُفعَّل من متغيرات الخادم الاختيارية:{" "}
                  <code dir="ltr">{provider.key_masked || "مخفي"}</code>
                </p>
              )
            ) : (
              <p>لا يوجد مفتاح بعد. الصق مفتاح المزوّد أدناه ثم احفظه لتفعيله.</p>
            )}
            <small>
              {provider.configured
                ? provider.key_source === "app"
                  ? "يمكنك إدخال مفتاح جديد لاستبدال المحفوظ في أي وقت."
                  : "أدخل مفتاحاً خاصاً بك أدناه ليصبح هو المستخدم بدلاً من مفتاح الخادم."
                : "يُحفظ المفتاح محلياً ولا يظهر كاملاً مرة أخرى بعد الحفظ."}
            </small>
          </div>
        </div>
      ) : (
        <div className="provider-key-state is-ready">
          <Server size={16} />
          <div>
            <p>
              العنوان الفعّال: <code dir="ltr">{provider.base_url}</code>
            </p>
            <small>
              {provider.saved_in_app
                ? "إعدادات مخصصة محفوظة داخل التطبيق. يمكنك تعديل العنوان أو النماذج المخصصة ثم الحفظ."
                : "القيمة الافتراضية أو قيمة متغيرات الخادم. عدّل العنوان أو أضف أسماء أي نماذج تستخدمها."}
            </small>
          </div>
        </div>
      )}

      <div className={isLocal ? "provider-form-grid" : "provider-form-stack"}>
        {isCloud ? (
          <div className="field">
            <label htmlFor={`provider-key-${provider.id}`}>
              مفتاح الواجهة البرمجية (API Key)
            </label>
            <div className="secret-input">
              <input
                id={`provider-key-${provider.id}`}
                className="text-input"
                type={showKey ? "text" : "password"}
                dir="ltr"
                value={keyInput}
                onChange={(event) => {
                  setKeyInput(event.target.value);
                  setError("");
                  setTestResult(null);
                }}
                placeholder={
                  provider.configured ? "أدخل مفتاحاً جديداً للاستبدال" : "ألصق المفتاح هنا"
                }
                autoComplete="off"
                spellCheck={false}
                disabled={saving || removing}
              />
              <button
                type="button"
                className="icon-btn secret-toggle"
                onClick={() => setShowKey((value) => !value)}
                aria-label={showKey ? "إخفاء المفتاح" : "إظهار المفتاح"}
                title={showKey ? "إخفاء المفتاح" : "إظهار المفتاح"}
                disabled={saving || removing}
              >
                {showKey ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
            <span className="field-hint">
              الصق المفتاح كما نسخته من لوحة تحكم المزوّد دون مسافات أو أسطر إضافية.
            </span>
          </div>
        ) : (
          <div className="field">
            <label htmlFor={`provider-url-${provider.id}`}>
              عنوان الخدمة المحلية (Ollama أو LM Studio)
            </label>
            <input
              id={`provider-url-${provider.id}`}
              className="text-input"
              dir="ltr"
              value={baseUrl}
              onChange={(event) => {
                setBaseUrl(event.target.value);
                setError("");
                setTestResult(null);
              }}
              placeholder="http://localhost:11434/v1"
              autoComplete="off"
              spellCheck={false}
              disabled={saving || removing}
            />
            <span className="field-hint">
              عنوان الخادم المتوافق مع OpenAI: استخدم{" "}
              <code dir="ltr">http://localhost:11434/v1</code> لـ Ollama أو{" "}
              <code dir="ltr">http://localhost:1234/v1</code> لـ LM Studio. يمكنك أيضاً لصق
              عنوان المحادثة الكامل مثل <code dir="ltr">/api/v1/chat</code> وسيُصحَّح تلقائياً.
            </span>
          </div>
        )}
        <div className="field">
          <label htmlFor={`provider-models-${provider.id}`}>
            {isLocal ? "نماذج إضافية منزّلة على جهازك" : "أسماء نماذج مخصصة (اختياري)"}
          </label>
          <textarea
            id={`provider-models-${provider.id}`}
            className="text-area"
            dir="ltr"
            rows={2}
            value={modelsText}
            onChange={(event) => {
              setModelsText(event.target.value);
              setError("");
              setTestResult(null);
            }}
            placeholder={isLocal ? "qwen2.5:14b\nllama3.2:latest" : "gpt-6.3-astra\nopenai/gpt-6.2-sol"}
            spellCheck={false}
            disabled={saving || removing}
          />
          <span className="field-hint">
            {isLocal ? (
              <>
                اسم نموذج واحد في كل سطر أو مفصولاً بفواصل، مثل{" "}
                <code dir="ltr">google/gemma-3-4b</code> في LM Studio. يجب تنزيل النموذج أو
                تحميله في الخدمة المحلية أولاً.
              </>
            ) : (
              <>
                اسم نموذج واحد في كل سطر أو مفصولاً بفواصل. القائمة أعلاه اقتراحات فقط:
                اكتب اسم النموذج كما يقدّمه المزوّد حتى لو لم يظهر فيها. يمكنك أيضاً كتابة
                أي اسم نموذج مباشرة عند إنشاء الوكيل أو تعديله.
              </>
            )}
          </span>
        </div>
      </div>

      {error && (
        <p className="provider-error" role="alert">
          <AlertTriangle size={14} /> {error}
        </p>
      )}

      <div className="provider-actions">
        <button
          type="button"
          className="btn btn-primary btn-small"
          onClick={() => void save()}
          disabled={
            saving || testing || removing || (isCloud && !keyInput.trim() && !dirtyModels)
          }
        >
          {saving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
          {isCloud
            ? keyInput.trim()
              ? provider.saved_in_app
                ? "استبدال المفتاح"
                : provider.configured
                  ? "حفظ مفتاح جديد"
                  : "حفظ المفتاح"
              : "حفظ النماذج"
            : "حفظ الإعدادات"}
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-small"
          onClick={() => void test()}
          disabled={testing || saving || removing}
        >
          {testing ? <Loader2 size={15} className="spin" /> : <PlugZap size={15} />}
          اختبار الاتصال
        </button>
        {provider.saved_in_app && !confirmRemove && (
          <button
            type="button"
            className="btn btn-danger btn-small"
            onClick={() => setConfirmRemove(true)}
            disabled={saving || testing || removing}
          >
            <Trash2 size={14} />
            {isCloud ? "إزالة الإعدادات المحفوظة" : "إعادة الافتراضي"}
          </button>
        )}
      </div>

      {confirmRemove && (
        <div className="provider-confirm" role="alert">
          <p>
            {isCloud
              ? provider.custom_models.length > 0
                ? "سيُحذف المفتاح المحفوظ داخل التطبيق (إن وُجد) والنماذج المخصصة. إن وُجد مفتاح في متغيرات الخادم فسيعود العمل به، وإلا سيصبح المزوّد غير مهيأ."
                : "سيُحذف المفتاح المحفوظ داخل التطبيق. إن وُجد مفتاح في متغيرات الخادم فسيعود العمل به، وإلا سيصبح المزوّد غير مهيأ."
              : "ستعود إعدادات الاتصال المحلي إلى القيمة الافتراضية أو متغيرات الخادم، وتُحذف النماذج المضافة."}
          </p>
          <div className="provider-confirm-actions">
            <button
              type="button"
              className="btn btn-danger btn-small"
              onClick={() => void remove()}
              disabled={removing}
            >
              {removing ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
              تأكيد الحذف
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => setConfirmRemove(false)}
              disabled={removing}
            >
              إلغاء
            </button>
          </div>
        </div>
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
          {testResult.ok && testResult.latency_ms > 0 && (
            <small>زمن الاستجابة: {formatNumber(testResult.latency_ms)} مللي ثانية</small>
          )}
          {testResult.ok && testResult.available_models.length > 0 && (
            <div className="provider-discovered">
              <span className="provider-field-label">نماذج اكتشفها الخادم</span>
              <div className="provider-model-chips">
                {testResult.available_models.map((model) => (
                  <code key={model} dir="ltr">
                    {model}
                  </code>
                ))}
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-small provider-add-discovered"
                onClick={addDiscovered}
              >
                إضافة النماذج المكتشفة إلى النماذج المخصصة
              </button>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export function ProvidersPage({
  providers,
  onProviderUpdated,
  onManageAgents,
  notify,
}: ProvidersPageProps) {
  const cloudProviders = providers.filter((provider) => provider.requires_key);
  const readyCloud = cloudProviders.filter((provider) => provider.configured).length;
  const appSaved = providers.filter((provider) => provider.saved_in_app).length;
  const envKeys = providers.filter((provider) => provider.key_source === "env").length;

  const ordered = [
    ...providers.filter((provider) => !provider.is_demo && provider.id !== "ollama"),
    ...providers.filter((provider) => provider.id === "ollama"),
    ...providers.filter((provider) => provider.is_demo),
  ];

  return (
    <div className="page-scroll">
      <div className="page-container">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">اتصال النماذج اللغوية</span>
            <h1>المزوّدون</h1>
            <p>
              اربط النماذج السحابية بمفاتيح واجهاتها البرمجية أو شغّل نماذج Ollama / LM Studio
              المحلية من داخل التطبيق، دون تحرير ملفات أو إعادة تشغيل الخادم. قوائم النماذج
              المقترحة ليست قوائم حصرية: أضف أسماء أي نماذج تستخدمها أو اكتبها مباشرة عند إنشاء
              الوكيل. تُحفظ الإعدادات فوراً في قاعدة البيانات المحلية وتظهر مباشرة في نموذج
              إنشاء الوكلاء.
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-primary" onClick={onManageAgents}>
              <Bot size={16} />
              إدارة الوكلاء
            </button>
          </div>
        </header>

        <div className="agents-summary">
          <span className="summary-chip">
            <Cloud size={15} /> المزوّدات السحابية الجاهزة: {formatNumber(readyCloud)} من{" "}
            {formatNumber(cloudProviders.length)}
          </span>
          <span className="summary-chip">
            <KeyRound size={15} /> إعدادات محفوظة داخل التطبيق: {formatNumber(appSaved)}
          </span>
          <span className={`summary-chip ${envKeys > 0 ? "" : "is-muted"}`}>
            <Server size={15} /> مفاتيح من متغيرات الخادم: {formatNumber(envKeys)}
          </span>
          <span className="summary-chip is-muted">
            <ShieldCheck size={15} /> المفاتيح تُخزَّن محلياً ولا تُعرض كاملة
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

        <div className="providers-grid">
          {ordered.map((provider) => (
            <ProviderCard
              key={provider.id}
              provider={provider}
              onProviderUpdated={onProviderUpdated}
              notify={notify}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
