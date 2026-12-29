import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Archive,
  Camera,
  Database,
  ExternalLink,
  FileText,
  FolderOpen,
  HardDrive,
  Info,
  Loader2,
  Puzzle,
  RotateCcw,
  Save,
} from "lucide-react";
import type { StorageInfo, StorageOpenTarget, StorageSettingsPayload } from "../types";
import { api, ApiError } from "../lib/api";

type EditableKey =
  | "files_dir"
  | "backups_dir"
  | "screenshots_dir"
  | "documents_dir"
  | "skills_dir";

interface SettingsPageProps {
  storage: StorageInfo | null;
  onUpdated: (storage: StorageInfo) => void | Promise<void>;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

const FIELDS: {
  key: EditableKey;
  label: string;
  description: string;
  icon: typeof FolderOpen;
  placeholder: string;
}[] = [
  {
    key: "files_dir",
    label: "مجلد عمل الوكلاء (ملفات المعرفة)",
    description:
      "الدليل الحالي الذي تعمل فيه أدوات الملفات: يقرأ منه الوكلاء ملفات المعرفة، وفيه تُنشأ الملفات الجديدة وتُعدَّل الملفات الموجودة بعد موافقتك.",
    icon: FolderOpen,
    placeholder: "C:\\Users\\Name\\Wakil\\data\\files",
  },
  {
    key: "backups_dir",
    label: "مجلد النسخ الاحتياطية",
    description:
      "قبل كل تعديل ناجح على ملف معرفة تُحفظ نسخة من محتواه السابق هنا، ولا تُحذف النسخ الاحتياطية تلقائياً.",
    icon: Archive,
    placeholder: "C:\\Users\\Name\\Wakil\\data\\file_backups",
  },
  {
    key: "screenshots_dir",
    label: "مجلد لقطات الشاشة",
    description:
      "كل لقطة يلتقطها الوكلاء عبر أداة التقاط الشاشة تُحفظ هنا كملف PNG مستقل، إضافة إلى نسخة الإرفاق البصري.",
    icon: Camera,
    placeholder: "C:\\Users\\Name\\Wakil\\data\\screenshots",
  },
  {
    key: "documents_dir",
    label: "مجلد المستندات المرفوعة",
    description:
      "ملفات PDF وCSV التي ترفعها من صفحة «المستندات» تُخزَّن هنا بعد فهرستها دلالياً.",
    icon: FileText,
    placeholder: "C:\\Users\\Name\\Wakil\\data\\documents",
  },
  {
    key: "skills_dir",
    label: "مجلد مكتبة المهارات",
    description:
      "ملفات JSON التي تُحمَّل منها المهارات المتاحة لتركيبها على الوكلاء.",
    icon: Puzzle,
    placeholder: "C:\\Users\\Name\\Wakil\\data\\skills",
  },
];

const READONLY_FIELDS: {
  key: "db_path" | "business_db_path" | "app_data_dir";
  label: string;
  description: string;
  icon: typeof FolderOpen;
}[] = [
  {
    key: "db_path",
    label: "قاعدة بيانات المنصة",
    description: "الوكلاء والتنفيذات والتكاملات والإعدادات المحفوظة داخل التطبيق.",
    icon: Database,
  },
  {
    key: "business_db_path",
    label: "قاعدة بيانات الأعمال التجريبية",
    description: "بيانات المبيعات والعملاء والموظفين التي تستعلم منها أداة قاعدة البيانات للقراءة فقط.",
    icon: HardDrive,
  },
  {
    key: "app_data_dir",
    label: "مجلد بيانات التطبيق",
    description: "المجلد الرئيسي الذي يحتوي بيانات «وكيل» على هذا الجهاز (وفي نسخة سطح المكتب يحتوي مجلد السجلات).",
    icon: HardDrive,
  },
];

function storageDraft(storage: StorageInfo): Record<EditableKey, string> {
  return {
    files_dir: storage.files_dir,
    backups_dir: storage.backups_dir,
    screenshots_dir: storage.screenshots_dir,
    documents_dir: storage.documents_dir,
    skills_dir: storage.skills_dir,
  };
}

export function SettingsPage({ storage, onUpdated, notify }: SettingsPageProps) {
  const [draft, setDraft] = useState<Record<EditableKey, string>>({
    files_dir: "",
    backups_dir: "",
    screenshots_dir: "",
    documents_dir: "",
    skills_dir: "",
  });
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [opening, setOpening] = useState<StorageOpenTarget | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (storage) setDraft(storageDraft(storage));
  }, [storage]);

  const dirtyKeys = useMemo(() => {
    if (!storage) return [] as EditableKey[];
    return FIELDS.map((field) => field.key).filter(
      (key) => draft[key].trim() !== storage[key].trim(),
    );
  }, [draft, storage]);

  if (!storage) {
    return (
      <div className="page-scroll">
        <div className="page-container settings-page">
          <div className="settings-state">
            <Loader2 size={24} className="spin" />
            <p>جارٍ تحميل مواقع الملفات…</p>
          </div>
        </div>
      </div>
    );
  }

  const customizedSet = new Set(storage.customized);

  const handleSave = async () => {
    if (saving || dirtyKeys.length === 0) return;
    setSaving(true);
    setError("");
    const payload: StorageSettingsPayload = {};
    for (const key of dirtyKeys) {
      payload[key] = draft[key].trim();
    }
    try {
      const updated = await api.saveStorageSettings(payload);
      await onUpdated(updated);
      setDraft(storageDraft(updated));
      notify("تم حفظ مواقع الملفات الجديدة وأصبحت فعّالة فوراً.", "success");
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر حفظ مواقع الملفات. حاول مرة أخرى.";
      setError(message);
      notify(message, "error");
    } finally {
      setSaving(false);
    }
  };

  const handleResetAll = async () => {
    if (resetting) return;
    setResetting(true);
    setError("");
    try {
      const updated = await api.resetStorageSettings();
      await onUpdated(updated);
      setDraft(storageDraft(updated));
      notify("تمت إعادة جميع مواقع الملفات إلى المواقع الافتراضية.", "success");
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر إعادة تعيين مواقع الملفات. حاول مرة أخرى.";
      setError(message);
      notify(message, "error");
    } finally {
      setResetting(false);
    }
  };

  const handleOpen = async (target: StorageOpenTarget) => {
    if (opening) return;
    setOpening(target);
    setError("");
    try {
      const result = await api.openStorageLocation(target);
      notify(result.message || "تم فتح الموقع في مستكشف الملفات.", "success");
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "تعذّر فتح الموقع في مستكشف الملفات.";
      setError(message);
      notify(message, "error");
    } finally {
      setOpening(null);
    }
  };

  const busy = saving || resetting || opening !== null;

  return (
    <div className="page-scroll">
      <div className="page-container settings-page">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">مساحة العمل والملفات</span>
            <h1>الإعدادات</h1>
            <p>
              اعرف أين يحفظ «وكيل» الملفات التي يستخدمها، وعدّل مواقع المجلدات الأساسية
              بسهولة.
            </p>
          </div>
          <div className="page-actions">
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => void handleResetAll()}
              disabled={busy}
            >
              {resetting ? <Loader2 size={15} className="spin" /> : <RotateCcw size={15} />}
              إعادة الافتراضي للكل
            </button>
            <button
              type="button"
              className="btn btn-primary btn-small"
              onClick={() => void handleSave()}
              disabled={busy || dirtyKeys.length === 0}
            >
              {saving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
              حفظ المواقع
            </button>
          </div>
        </header>

        <div className="settings-summary">
          <span className={`summary-chip ${storage.is_desktop ? "" : "is-muted"}`}>
            <HardDrive size={15} />
            {storage.is_desktop ? "نسخة سطح المكتب" : "خادم محلي"}
          </span>
          <span className="summary-chip">
            <FolderOpen size={15} />
            {storage.customized.length > 0
              ? `${storage.customized.length} مواقع مخصصة من ${FIELDS.length}`
              : "جميع المواقع افتراضية"}
          </span>
          {dirtyKeys.length > 0 && (
            <span className="summary-chip settings-dirty-chip">
              <AlertTriangle size={14} />
              {dirtyKeys.length} تغييرات غير محفوظة
            </span>
          )}
        </div>

        {error && (
          <p className="form-error settings-error" role="alert">
            <AlertTriangle size={14} /> {error}
          </p>
        )}

        <section className="settings-note" role="note">
          <Info size={17} />
          <p>
            تغيير موقع مجلد يُنشئ المجلد الجديد إن لم يكن موجوداً ويستخدمه «وكيل» من الآن،
            لكنه <b>لا ينقل الملفات الموجودة تلقائياً</b>؛ انقلها يدوياً إن أردت أن تجدها في
            الموقع الجديد. أدخل مساراً مطلقاً على جهازك.
          </p>
        </section>

        <section className="settings-section" aria-label="مجلدات قابلة للتغيير">
          <div className="settings-section-head">
            <div>
              <h2>
                <FolderOpen size={17} /> مجلدات قابلة للتغيير
              </h2>
              <p>
                هذه المجلدات تُستخدم مباشرة في الأدوات والمستندات والمهارات، وتُحفظ مواقعها
                داخل قاعدة البيانات المحلية.
              </p>
            </div>
          </div>

          <div className="settings-path-list">
            {FIELDS.map((field) => {
              const Icon = field.icon;
              const isCustomized = customizedSet.has(field.key);
              const defaultPath = storage.defaults[field.key] ?? "";
              const changed = draft[field.key].trim() !== storage[field.key].trim();
              return (
                <article key={field.key} className="settings-path-card">
                  <div className="settings-path-head">
                    <span className="settings-path-icon">
                      <Icon size={18} />
                    </span>
                    <div className="settings-path-copy">
                      <h3>
                        {field.label}
                        {isCustomized && (
                          <span className="settings-custom-badge">موقع مخصص</span>
                        )}
                      </h3>
                      <p>{field.description}</p>
                    </div>
                    <div className="settings-path-actions">
                      <button
                        type="button"
                        className="ghost-mini-btn settings-open-btn"
                        onClick={() => void handleOpen(field.key)}
                        disabled={busy || changed}
                        title={
                          changed
                            ? "احفظ التغيير أولاً لفتح الموقع الجديد"
                            : "فتح الموقع المحفوظ في مستكشف الملفات"
                        }
                      >
                        {opening === field.key ? (
                          <Loader2 size={12} className="spin" />
                        ) : (
                          <ExternalLink size={12} />
                        )}
                        فتح
                      </button>
                      <button
                        type="button"
                        className="ghost-mini-btn settings-default-btn"
                        onClick={() =>
                          setDraft((prev) => ({ ...prev, [field.key]: defaultPath }))
                        }
                        disabled={busy || draft[field.key].trim() === defaultPath.trim()}
                        title="إعادة هذا الحقل إلى المسار الافتراضي"
                      >
                        <RotateCcw size={12} /> الافتراضي
                      </button>
                    </div>
                  </div>
                  <input
                    id={`storage-${field.key}`}
                    className="text-input settings-path-input"
                    dir="ltr"
                    value={draft[field.key]}
                    onChange={(event) => {
                      setDraft((prev) => ({ ...prev, [field.key]: event.target.value }));
                      setError("");
                    }}
                    placeholder={field.placeholder}
                    autoComplete="off"
                    spellCheck={false}
                    disabled={busy}
                    aria-label={field.label}
                  />
                  <div className="settings-path-foot">
                    <span className="settings-path-default">
                      الافتراضي: <code dir="ltr">{defaultPath}</code>
                    </span>
                    {changed && <span className="settings-changed">تغيير غير محفوظ</span>}
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        <section className="settings-section" aria-label="ملفات ومواقع للقراءة فقط">
          <div className="settings-section-head">
            <div>
              <h2>
                <Database size={17} /> ملفات ومواقع أخرى (للقراءة فقط)
              </h2>
              <p>
                هذه المسارات يحدّدها مجلد بيانات التطبيق وإعدادات البيئة؛ يمكن معرفة أماكنها
                هنا دون تعديلها من الواجهة.
              </p>
            </div>
          </div>
          <div className="settings-readonly-grid">
            {READONLY_FIELDS.map((field) => {
              const Icon = field.icon;
              return (
                <article key={field.key} className="settings-readonly-card">
                  <span className="settings-path-icon">
                    <Icon size={17} />
                  </span>
                  <div>
                    <div className="settings-readonly-head">
                      <h3>{field.label}</h3>
                      <button
                        type="button"
                        className="ghost-mini-btn settings-open-btn"
                        onClick={() => void handleOpen(field.key)}
                        disabled={busy}
                        title="فتح موقع الملف في مستكشف الملفات"
                      >
                        {opening === field.key ? (
                          <Loader2 size={12} className="spin" />
                        ) : (
                          <ExternalLink size={12} />
                        )}
                        فتح
                      </button>
                    </div>
                    <p>{field.description}</p>
                    <code dir="ltr">{storage[field.key]}</code>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
}
