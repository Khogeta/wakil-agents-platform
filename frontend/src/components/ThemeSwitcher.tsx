import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Check, ChevronDown, Palette } from "lucide-react";
import {
  THEMES,
  THEME_STORAGE_KEY,
  applyTheme,
  getStoredTheme,
  saveTheme,
  themeById,
  type ThemeId,
} from "../lib/theme";

export function ThemeSwitcher() {
  const [theme, setTheme] = useState<ThemeId>(() => getStoredTheme());
  const [open, setOpen] = useState(false);
  const [menuStyle, setMenuStyle] = useState<CSSProperties>({});
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLUListElement>(null);
  const current = themeById(theme);

  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY) return;
      const next = getStoredTheme();
      setTheme(next);
      applyTheme(next);
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  useEffect(() => {
    if (!open) return;
    const closeOnOutside = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (
        target &&
        (triggerRef.current?.contains(target) || menuRef.current?.contains(target))
      ) {
        return;
      }
      setOpen(false);
    };
    const closeOnKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const close = () => setOpen(false);
    document.addEventListener("mousedown", closeOnOutside);
    document.addEventListener("touchstart", closeOnOutside);
    document.addEventListener("keydown", closeOnKey);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("mousedown", closeOnOutside);
      document.removeEventListener("touchstart", closeOnOutside);
      document.removeEventListener("keydown", closeOnKey);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [open]);

  const toggleMenu = () => {
    if (!open && triggerRef.current) {
      const rect = triggerRef.current.getBoundingClientRect();
      setMenuStyle({
        position: "fixed",
        left: rect.left,
        bottom: window.innerHeight - rect.top + 8,
        width: Math.max(rect.width, 236),
      });
    }
    setOpen((value) => !value);
  };

  const choose = (next: ThemeId) => {
    setTheme(next);
    saveTheme(next);
    setOpen(false);
  };

  return (
    <div className="theme-switcher">
      <button
        ref={triggerRef}
        type="button"
        className="theme-trigger"
        onClick={toggleMenu}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`تغيير مظهر التطبيق — الحالي: ${current.label}`}
        title="تغيير مظهر التطبيق"
      >
        <Palette size={16} />
        <span className="theme-trigger-label">المظهر</span>
        <span className="theme-trigger-value">{current.label}</span>
        <span className="theme-trigger-dots" aria-hidden="true">
          <i style={{ background: current.swatch[2] }} />
        </span>
        <ChevronDown size={14} className={open ? "is-rotated" : ""} />
      </button>

      {open && (
        <ul
          ref={menuRef}
          className="theme-menu"
          role="listbox"
          aria-label="اختر مظهر التطبيق"
          style={menuStyle}
        >
          {THEMES.map((option) => (
            <li key={option.id}>
              <button
                type="button"
                role="option"
                aria-selected={option.id === theme}
                className={`theme-option ${option.id === theme ? "is-active" : ""}`}
                onClick={() => choose(option.id)}
              >
                <span
                  className="theme-swatch"
                  style={{
                    background: `linear-gradient(135deg, ${option.swatch[0]} 0 55%, ${option.swatch[1]} 55% 100%)`,
                  }}
                  aria-hidden="true"
                >
                  <i style={{ background: option.swatch[2] }} />
                </span>
                <span className="theme-option-text">
                  <strong>{option.label}</strong>
                  <small>{option.hint}</small>
                </span>
                {option.id === theme && <Check size={15} />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
