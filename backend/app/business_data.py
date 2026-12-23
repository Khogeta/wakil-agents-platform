"""تهيئة قاعدة البيانات التجريبية للشركة (مبيعات، عملاء، موظفون)."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .config import get_settings

DATASET_VERSION = "1"

MONTHS = [
    ("2025-01", "يناير", 1, 182000, 170000, 420),
    ("2025-02", "فبراير", 1, 195000, 180000, 445),
    ("2025-03", "مارس", 1, 214000, 200000, 480),
    ("2025-04", "أبريل", 2, 205000, 210000, 470),
    ("2025-05", "مايو", 2, 228000, 215000, 510),
    ("2025-06", "يونيو", 2, 241000, 230000, 540),
    ("2025-07", "يوليو", 3, 236000, 240000, 525),
    ("2025-08", "أغسطس", 3, 219000, 225000, 490),
    ("2025-09", "سبتمبر", 3, 262000, 245000, 575),
    ("2025-10", "أكتوبر", 4, 275000, 260000, 600),
    ("2025-11", "نوفمبر", 4, 289000, 270000, 625),
    ("2025-12", "ديسمبر", 4, 318000, 290000, 680),
]

REGIONS = [("الرياض", 0.50), ("جدة", 0.30), ("الدمام", 0.20)]
PRODUCTS = [("الحلول السحابية", 0.45), ("تحليلات الذكاء الاصطناعي", 0.35), ("الدعم المؤسسي", 0.20)]

CUSTOMERS = [
    ("شركة الأفق للتجزئة", "شركات", "الرياض", "2023-02-11", 184000, 1),
    ("مؤسسة النخبة الطبية", "شركات", "جدة", "2024-05-03", 96000, 1),
    ("مجموعة البحر الأحمر", "شركات", "جدة", "2022-11-20", 312000, 1),
    ("شركة مدار للاتصالات", "شركات", "الرياض", "2025-01-15", 145000, 1),
    ("هيئة تطوير المدينة", "قطاع حكومي", "الرياض", "2023-08-01", 420000, 1),
    ("أمانة المنطقة الشرقية", "قطاع حكومي", "الدمام", "2024-02-18", 268000, 1),
    ("سارة العتيبي", "أفراد", "الرياض", "2025-03-22", 8400, 1),
    ("عبدالله القحطاني", "أفراد", "الدمام", "2024-09-10", 5600, 1),
    ("نورة الشهري", "أفراد", "جدة", "2025-06-05", 11200, 1),
    ("فيصل الدوسري", "أفراد", "الرياض", "2023-12-01", 3200, 0),
    ("شركة روافد اللوجستية", "شركات", "الدمام", "2024-07-27", 74000, 1),
    ("مركز الابتكار الصحي", "قطاع حكومي", "جدة", "2025-02-09", 156000, 1),
]

EMPLOYEES = [
    ("ريم الحربي", "الهندسة", "مهندسة ذكاء اصطناعي أولى", "2022-03-14", 21000, 4.8),
    ("خالد الزهراني", "الهندسة", "مهندس بيانات", "2023-06-01", 16000, 4.3),
    ("لمى السبيعي", "المبيعات", "مديرة حسابات كبرى", "2021-09-12", 19000, 4.6),
    ("ماجد العنزي", "المبيعات", "ممثل مبيعات", "2024-01-21", 11000, 3.9),
    ("هند الغامدي", "التسويق", "أخصائية محتوى", "2023-10-09", 10500, 4.1),
    ("طلال المطيري", "التسويق", "مدير حملات", "2022-05-30", 15000, 4.0),
    ("دانة الشمري", "الموارد البشرية", "أخصائية موارد بشرية", "2024-04-07", 9800, 4.2),
    ("سلطان البقمي", "المالية", "محلل مالي", "2023-01-16", 13500, 4.4),
    ("عهود الجهني", "المالية", "مراقبة تكاليف", "2025-02-03", 9200, 3.8),
    ("بدر السهلي", "الهندسة", "قائد فريق المنصات", "2020-11-11", 24000, 4.7),
]


def _build_database(path: Path) -> None:
    temp = path.with_suffix(".building.db")
    if temp.exists():
        temp.unlink()
    conn = sqlite3.connect(temp)
    try:
        conn.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                month_name TEXT NOT NULL,
                quarter INTEGER NOT NULL,
                region TEXT NOT NULL,
                product TEXT NOT NULL,
                revenue REAL NOT NULL,
                units INTEGER NOT NULL,
                target REAL NOT NULL
            );
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                segment TEXT NOT NULL,
                region TEXT NOT NULL,
                joined_date TEXT NOT NULL,
                lifetime_value REAL NOT NULL,
                active INTEGER NOT NULL
            );
            CREATE TABLE employees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                department TEXT NOT NULL,
                role TEXT NOT NULL,
                hire_date TEXT NOT NULL,
                salary REAL NOT NULL,
                performance_score REAL NOT NULL
            );
            CREATE INDEX idx_sales_month ON sales(month);
            CREATE INDEX idx_sales_product ON sales(product);
            """
        )
        for month, month_name, quarter, revenue, target, units in MONTHS:
            for region, region_share in REGIONS:
                for product, product_share in PRODUCTS:
                    share = region_share * product_share
                    conn.execute(
                        "INSERT INTO sales(month, month_name, quarter, region, product, revenue, units, target) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            month,
                            month_name,
                            quarter,
                            region,
                            product,
                            round(revenue * share, 2),
                            max(1, round(units * share)),
                            round(target * share, 2),
                        ),
                    )
        conn.executemany(
            "INSERT INTO customers(name, segment, region, joined_date, lifetime_value, active) VALUES (?, ?, ?, ?, ?, ?)",
            CUSTOMERS,
        )
        conn.executemany(
            "INSERT INTO employees(name, department, role, hire_date, salary, performance_score) VALUES (?, ?, ?, ?, ?, ?)",
            EMPLOYEES,
        )
        conn.execute("INSERT INTO meta(key, value) VALUES ('dataset_version', ?)", (DATASET_VERSION,))
        conn.commit()
    finally:
        conn.close()
    os.replace(temp, path)


def ensure_business_db(path: Path | None = None) -> Path:
    """ينشئ قاعدة البيانات التجريبية مرة واحدة إذا لم تكن موجودة أو كانت بنسخة قديمة."""
    path = path or get_settings().business_db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                row = conn.execute("SELECT value FROM meta WHERE key = 'dataset_version'").fetchone()
            finally:
                conn.close()
            if row and row[0] == DATASET_VERSION:
                return path
        except sqlite3.DatabaseError:
            pass
    _build_database(path)
    return path
