import {
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertTriangle,
  Bot,
  Database,
  FileSearch,
  FileSpreadsheet,
  FileText,
  Files,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import type { DocumentInfo, DocumentSearchResponse } from "../types";
import { api, ApiError } from "../lib/api";
import { formatNumber, formatShortDate } from "../lib/format";

interface DocumentsPageProps {
  documents: DocumentInfo[];
  onRefresh: () => Promise<void>;
  onManageAgents: () => void;
  notify: (message: string, tone?: "success" | "error" | "info") => void;
}

const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".csv"];
const TOP_K_OPTIONS = [2, 4, 6, 8];

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 بايت";
  if (bytes < 1024) return `${bytes} بايت`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} ك.ب`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} م.ب`;
}

function isSupportedFile(file: File): boolean {
  const lower = file.name.toLowerCase();
  return ALLOWED_EXTENSIONS.some((extension) => lower.endsWith(extension));
}

function isPdfName(name: string): boolean {
  return name.toLowerCase().endsWith(".pdf");
}

export function DocumentsPage({
  documents,
  onRefresh,
  onManageAgents,
  notify,
}: DocumentsPageProps) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [dragging, setDragging] = useState(false);

  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(4);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [result, setResult] = useState<DocumentSearchResponse | null>(null);

  const [refreshing, setRefreshing] = useState(false);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState("");

  const fileInputRef = useRef<HTMLInputElement>(null);

  const totalChunks = documents.reduce((total, document) => total + document.chunk_count, 0);
  const pdfCount = documents.filter((document) => document.kind === "pdf").length;
  const csvCount = documents.filter((document) => document.kind === "csv").length;
  const embeddingModel = documents[0]?.embedding_model ?? "wakil-hash-384-v1";

  const chooseFile = (next: File | null) => {
    if (!next) return;
    if (!isSupportedFile(next)) {
      setFile(null);
      setUploadError("نوع الملف غير مدعوم. الأنواع المسموحة: PDF و CSV فقط.");
      return;
    }
    if (next.size === 0) {
      setFile(null);
      setUploadError("الملف فارغ ولا يحتوي على بيانات. اختر ملفاً آخر.");
      return;
    }
    if (next.size > MAX_UPLOAD_BYTES) {
      setFile(null);
      setUploadError("حجم الملف يتجاوز الحد الأقصى المسموح (15 ميجابايت).");
      return;
    }
    setUploadError("");
    setFile(next);
  };

  const clearFile = () => {
    setFile(null);
    setUploadError("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const openFilePicker = () => {
    if (uploading) return;
    fileInputRef.current?.click();
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (uploading) return;
    const dropped = event.dataTransfer.files?.[0] ?? null;
    chooseFile(dropped);
  };

  const submitUpload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file) {
      setUploadError("اختر ملف PDF أو CSV أولاً.");
      return;
    }
    setUploading(true);
    setUploadError("");
    try {
      const created = await api.uploadDocument(file, title);
      notify(
        `تم رفع المستند «${created.title}» وفهرسته إلى ${formatNumber(created.chunk_count)} مقطعاً دلالياً.`,
      );
      clearFile();
      setTitle("");
      setResult(null);
      await onRefresh();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر رفع المستند. تأكد من أن الخادم يعمل ثم حاول مرة أخرى.";
      setUploadError(message);
      notify(message, "error");
    } finally {
      setUploading(false);
    }
  };

  const submitSearch = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanQuery = query.trim();
    if (!cleanQuery) {
      setSearchError("اكتب سؤالاً أو عبارة للبحث في المستندات.");
      return;
    }
    setSearching(true);
    setSearchError("");
    try {
      const response = await api.searchDocuments(cleanQuery, topK);
      setResult(response);
      if (response.result_count === 0) {
        notify(response.notice || "لم يُعثر على مقاطع مطابقة في المستندات.", "info");
      }
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر البحث في المستندات. تأكد من أن الخادم يعمل ثم حاول مرة أخرى.";
      setSearchError(message);
      notify(message, "error");
    } finally {
      setSearching(false);
    }
  };

  const refreshList = async () => {
    setRefreshing(true);
    setDeleteError("");
    try {
      await onRefresh();
    } catch (error) {
      const message =
        error instanceof ApiError ? error.message : "تعذّر تحديث قائمة المستندات.";
      setDeleteError(message);
      notify(message, "error");
    } finally {
      setRefreshing(false);
    }
  };

  const deleteDocument = async (document: DocumentInfo) => {
    setDeletingId(document.id);
    setDeleteError("");
    try {
      await api.deleteDocument(document.id);
      notify(`تم حذف المستند «${document.title}» ومقاطعه من فهرس البحث.`);
      setConfirmId(null);
      setResult(null);
      await onRefresh();
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : "تعذّر حذف المستند. تأكد من أن الخادم يعمل ثم حاول مرة أخرى.";
      setDeleteError(message);
      notify(message, "error");
    } finally {
      setDeletingId(null);
    }
  };

  const onDropzoneKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openFilePicker();
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container documents-page">
        <header className="page-head">
          <div>
            <span className="page-eyebrow">الذاكرة والاسترجاع</span>
            <h1>المستندات</h1>
            <p>
              ارفع مستندات PDF و CSV ليتم تحليلها وتقطيعها وفهرستها محلياً بتضمينات دلالية دون
              إرسال أي بيانات خارج جهازك. يستطيع الوكلاء بعد ذلك استخدام أداة «البحث في
              المستندات» لاسترجاع المقاطع الأكثر صلة والإجابة بمراجع موثقة مثل [1] مع اسم الملف
              وموضعه.
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-ghost btn-small" onClick={onManageAgents}>
              <Bot size={15} />
              تفعيل الأداة للوكلاء
            </button>
            <span className="summary-chip is-static">
              <Files size={15} /> {formatNumber(documents.length)} مستندات
            </span>
          </div>
        </header>

        <div className="agents-summary documents-summary">
          <span className="summary-chip">
            <Database size={15} /> المقاطع المفهرسة: {formatNumber(totalChunks)}
          </span>
          <span className="summary-chip is-muted">
            <FileText size={15} /> ملفات PDF: {formatNumber(pdfCount)}
          </span>
          <span className="summary-chip is-muted">
            <FileSpreadsheet size={15} /> ملفات CSV: {formatNumber(csvCount)}
          </span>
          <span className="summary-chip is-muted">
            <Sparkles size={15} /> التضمين: <code dir="ltr">{embeddingModel}</code>
          </span>
        </div>

        <div className="documents-grid">
          <section className="documents-card documents-upload" aria-labelledby="documents-upload-title">
            <div className="documents-card-head">
              <span className="documents-card-icon">
                <Upload size={20} />
              </span>
              <div>
                <h2 id="documents-upload-title">رفع مستند جديد</h2>
                <p>
                  الأنواع المدعومة PDF و CSV بحد أقصى 15 ميجابايت. يُحلَّل الملف ويُقسَّم إلى
                  مقاطع ويُفهرس دلالياً محلياً فور الرفع.
                </p>
              </div>
            </div>

            <form className="documents-upload-form" onSubmit={(event) => void submitUpload(event)}>
              <div
                className={`documents-dropzone-wrap ${dragging ? "is-dragging" : ""}`}
                onDragOver={(event) => {
                  event.preventDefault();
                  if (!uploading) setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
              >
                <button
                  type="button"
                  className={`documents-dropzone ${file ? "has-file" : ""}`}
                  onClick={openFilePicker}
                  onKeyDown={onDropzoneKeyDown}
                  disabled={uploading}
                  aria-label="اختيار ملف PDF أو CSV لرفعه"
                >
                  {file ? (
                    <>
                      <span className="documents-dropzone-icon is-selected">
                        {isPdfName(file.name) ? (
                          <FileText size={24} />
                        ) : (
                          <FileSpreadsheet size={24} />
                        )}
                      </span>
                      <span className="documents-dropzone-copy">
                        <strong>{file.name}</strong>
                        <small>
                          {isPdfName(file.name) ? "PDF" : "CSV"} · {formatBytes(file.size)} —
                          اضغط لاختيار ملف آخر
                        </small>
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="documents-dropzone-icon">
                        <Upload size={24} />
                      </span>
                      <span className="documents-dropzone-copy">
                        <strong>اسحب الملف إلى هنا أو اضغط للاختيار</strong>
                        <small>PDF أو CSV — حتى 15 ميجابايت</small>
                      </span>
                    </>
                  )}
                </button>
                {file && (
                  <button
                    type="button"
                    className="icon-btn danger-hover documents-file-clear"
                    onClick={clearFile}
                    disabled={uploading}
                    aria-label="إزالة الملف المحدد"
                    title="إزالة الملف المحدد"
                  >
                    <X size={16} />
                  </button>
                )}
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.csv,application/pdf,text/csv"
                  className="documents-file-input"
                  onChange={(event) => {
                    chooseFile(event.target.files?.[0] ?? null);
                  }}
                  disabled={uploading}
                  tabIndex={-1}
                  aria-hidden="true"
                />
              </div>

              <div className="documents-upload-row">
                <div className="field">
                  <label htmlFor="document-title">عنوان المستند (اختياري)</label>
                  <input
                    id="document-title"
                    className="text-input"
                    type="text"
                    value={title}
                    maxLength={120}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="مثال: سياسة الموارد البشرية 2026"
                    disabled={uploading}
                  />
                  <span className="field-hint">
                    يظهر في النتائج والمراجع؛ إن تركته فارغاً يُستخدم اسم الملف.
                  </span>
                </div>
                <button
                  type="submit"
                  className="btn btn-primary documents-upload-submit"
                  disabled={uploading || !file}
                >
                  {uploading ? (
                    <Loader2 size={16} className="spin" />
                  ) : (
                    <Upload size={16} />
                  )}
                  {uploading ? "جارٍ الرفع والفهرسة…" : "رفع وفهرسة"}
                </button>
              </div>

              {uploadError && (
                <p className="inline-warning documents-inline-error" role="alert">
                  <AlertTriangle size={15} />
                  {uploadError}
                </p>
              )}
            </form>
          </section>

          <section
            className="documents-card documents-search-card"
            aria-labelledby="documents-search-title"
          >
            <div className="documents-card-head">
              <span className="documents-card-icon is-sky">
                <FileSearch size={20} />
              </span>
              <div>
                <h2 id="documents-search-title">البحث الدلالي في المستندات</h2>
                <p>
                  اختبر الاسترجاع مباشرة: اكتب سؤالاً بصياغتك الطبيعية وسنعيد أكثر المقاطع صلة
                  مع مرجع لكل مقطع واسم الملف وموضعه ودرجة التطابق.
                </p>
              </div>
            </div>

            <form className="documents-search-form" onSubmit={(event) => void submitSearch(event)}>
              <div className="documents-search-row">
                <div className="documents-search-input">
                  <Search size={16} />
                  <input
                    type="text"
                    value={query}
                    maxLength={1000}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="مثال: ما مدة الإجازة المرضية؟"
                    aria-label="عبارة البحث في المستندات"
                    disabled={searching || documents.length === 0}
                  />
                </div>
                <select
                  className="select-input compact"
                  value={topK}
                  onChange={(event) => setTopK(Number(event.target.value))}
                  disabled={searching || documents.length === 0}
                  aria-label="عدد المقاطع المسترجعة"
                >
                  {TOP_K_OPTIONS.map((value) => (
                    <option key={value} value={value}>
                      أفضل {value} مقاطع
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  className="btn btn-primary btn-small"
                  disabled={searching || documents.length === 0 || !query.trim()}
                >
                  {searching ? <Loader2 size={15} className="spin" /> : <Search size={15} />}
                  بحث
                </button>
              </div>
              {documents.length === 0 && (
                <p className="documents-search-hint">
                  ارفع مستنداً واحداً على الأقل أعلاه لتتمكن من البحث الدلالي فيه.
                </p>
              )}
              {searchError && (
                <p className="inline-warning documents-inline-error" role="alert">
                  <AlertTriangle size={15} />
                  {searchError}
                </p>
              )}
            </form>

            {result && (
              <div className="documents-search-results" aria-live="polite">
                <div className="documents-search-result-head">
                  <span>
                    <strong>{formatNumber(result.result_count)}</strong> نتيجة لسؤال: «
                    {result.query}»
                  </span>
                  <button
                    type="button"
                    className="documents-clear-results"
                    onClick={() => setResult(null)}
                  >
                    <X size={13} />
                    مسح النتائج
                  </button>
                </div>
                {result.results.length === 0 ? (
                  <p className="documents-search-notice">
                    {result.notice || "لم يُعثر على مقاطع مطابقة في المستندات المرفوعة."}
                  </p>
                ) : (
                  <ol className="documents-result-list">
                    {result.results.map((item) => (
                      <li key={`${item.document_id}-${item.citation}-${item.location}`}>
                        <article className="documents-result-card">
                          <div className="documents-result-top">
                            <span className="source-citation-badge" dir="ltr">
                              {item.citation}
                            </span>
                            <div className="documents-result-title">
                              <strong>{item.title}</strong>
                              <span>
                                <code dir="ltr">{item.document}</code>
                                {item.location ? ` · ${item.location}` : ""}
                              </span>
                            </div>
                            <span className="documents-result-score">
                              تطابق {formatNumber(Math.round(item.score * 100))}%
                            </span>
                          </div>
                          <p className="documents-result-snippet">{item.content}</p>
                        </article>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </section>
        </div>

        <section className="documents-list-section" aria-labelledby="documents-list-title">
          <div className="section-heading documents-list-head">
            <span className="section-icon">
              <Files size={20} />
            </span>
            <div>
              <h2 id="documents-list-title">المستندات المفهرسة</h2>
              <p>كل مستند هنا محفوظ محلياً ومقسّم إلى مقاطع ذات تضمينات دلالية جاهزة للبحث.</p>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-small documents-refresh"
              onClick={() => void refreshList()}
              disabled={refreshing}
            >
              {refreshing ? (
                <Loader2 size={15} className="spin" />
              ) : (
                <RefreshCw size={15} />
              )}
              تحديث القائمة
            </button>
          </div>

          {deleteError && (
            <p className="inline-warning documents-inline-error" role="alert">
              <AlertTriangle size={15} />
              {deleteError}
            </p>
          )}

          {documents.length === 0 ? (
            <div className="empty-panel documents-empty">
              <span className="empty-panel-icon">
                <Files size={30} />
              </span>
              <h2>لا توجد مستندات مرفوعة بعد</h2>
              <p>
                ابدأ برفع ملف PDF أو CSV (مثل سياسات الشركة أو تقارير المبيعات) ليُفهرس محلياً،
                ثم فعّل أداة «البحث في المستندات» لأي وكيل من صفحة «الوكلاء» أو اختبر البحث
                مباشرة من الأعلى.
              </p>
              <button type="button" className="btn btn-primary" onClick={openFilePicker}>
                <Upload size={16} />
                رفع أول مستند
              </button>
            </div>
          ) : (
            <div className="documents-list-grid">
              {documents.map((document) => {
                const isPdf = document.kind === "pdf";
                const KindIcon = isPdf ? FileText : FileSpreadsheet;
                const confirming = confirmId === document.id;
                const deleting = deletingId === document.id;
                return (
                  <article
                    key={document.id}
                    className={`document-card ${isPdf ? "is-pdf" : "is-csv"}`}
                  >
                    <div className="document-card-head">
                      <span className="document-card-icon">
                        <KindIcon size={22} />
                      </span>
                      <div className="document-card-title">
                        <h3>{document.title}</h3>
                        <code dir="ltr">{document.filename}</code>
                      </div>
                      <span className="document-kind-pill">{isPdf ? "PDF" : "CSV"}</span>
                    </div>

                    <div className="document-card-stats">
                      <span>
                        <Database size={13} /> {formatNumber(document.chunk_count)} مقطعاً
                      </span>
                      {isPdf ? (
                        <span>{formatNumber(document.page_count)} صفحة</span>
                      ) : (
                        <span>{formatNumber(document.row_count)} صفاً</span>
                      )}
                      <span>{formatBytes(document.size_bytes)}</span>
                      <span>{formatNumber(document.char_count)} حرفاً</span>
                    </div>

                    <div className="document-card-foot">
                      <span className="document-card-date">
                        <Sparkles size={12} />
                        فُهرس {formatShortDate(document.created_at)} · {document.embedding_model}
                      </span>
                      {confirming ? (
                        <span className="document-delete-confirm">
                          <span>حذف المستند وفهرسه؟</span>
                          <button
                            type="button"
                            className="btn btn-danger btn-small"
                            onClick={() => void deleteDocument(document)}
                            disabled={deleting}
                          >
                            {deleting ? (
                              <Loader2 size={14} className="spin" />
                            ) : (
                              <Trash2 size={14} />
                            )}
                            حذف
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-small"
                            onClick={() => setConfirmId(null)}
                            disabled={deleting}
                          >
                            إلغاء
                          </button>
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-ghost btn-small danger-hover"
                          onClick={() => {
                            setConfirmId(document.id);
                            setDeleteError("");
                          }}
                          disabled={deleting}
                        >
                          <Trash2 size={14} />
                          حذف
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
