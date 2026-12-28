export type ThemeId = "cream" | "white" | "black" | "ocean" | "plum";

export interface ThemeOption {
  id: ThemeId;
  label: string;
  hint: string;
  dark: boolean;
  pageColor: string;
  swatch: [string, string, string];
}

export const THEME_STORAGE_KEY = "wakil:theme";

export const THEMES: ThemeOption[] = [
  {
    id: "cream",
    label: "كريمي",
    hint: "الدافئ الافتراضي",
    dark: false,
    pageColor: "#f6f4ef",
    swatch: ["#f6f4ef", "#ffffff", "#0c7565"],
  },
  {
    id: "white",
    label: "أبيض",
    hint: "فاتح وهادئ",
    dark: false,
    pageColor: "#f5f7fb",
    swatch: ["#f5f7fb", "#ffffff", "#2563eb"],
  },
  {
    id: "black",
    label: "أسود",
    hint: "داكن مركّز",
    dark: true,
    pageColor: "#090a0c",
    swatch: ["#090a0c", "#121417", "#2dd4bf"],
  },
  {
    id: "ocean",
    label: "أزرق ليلي",
    hint: "أزرق عميق",
    dark: true,
    pageColor: "#06111f",
    swatch: ["#06111f", "#0c1b2f", "#38bdf8"],
  },
  {
    id: "plum",
    label: "بنفسجي",
    hint: "غروب داكن",
    dark: true,
    pageColor: "#130b18",
    swatch: ["#130b18", "#1e1326", "#f472b6"],
  },
];

export function themeById(id: string | null | undefined): ThemeOption {
  return THEMES.find((theme) => theme.id === id) ?? THEMES[0];
}

export function getStoredTheme(): ThemeId {
  try {
    const stored = localStorage.getItem(THEME_STORAGE_KEY);
    return themeById(stored).id;
  } catch {
    return "cream";
  }
}

export function applyTheme(id: ThemeId): void {
  const theme = themeById(id);
  const root = document.documentElement;
  root.dataset.theme = theme.id;
  root.style.colorScheme = theme.dark ? "dark" : "light";
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.content = theme.pageColor;
}

export function saveTheme(id: ThemeId): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, id);
  } catch {
    // التخزين المحلي غير متاح؛ يبقى المظهر مطبّقاً لهذه الجلسة فقط.
  }
  applyTheme(id);
}

export function initTheme(): ThemeId {
  const theme = getStoredTheme();
  applyTheme(theme);
  return theme;
}
