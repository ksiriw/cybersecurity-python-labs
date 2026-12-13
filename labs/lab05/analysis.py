from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

RAW_COLUMNS = [
    "source_file",
    "card_index",
    "record_id",
    "observed_at",
    "group",
    "x",
    "y",
]
GROUPS = ["group-1", "group-2", "group-3", "group-4"]

# Тексти поля y, які означають дозволений пропуск, а не помилку
MISSING_Y = ["", "—"]

DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
MIN_PAIRS = 3


class CalculationError(ValueError):
    """Обчислення дало невизначене або нескінченне значення."""


class NoValidRowsError(ValueError):
    """Після очищення не залишилося жодного придатного рядка."""


@dataclass
class AnalysisResult:
    """Усі результати, які потрібно записати у вихідні файли."""

    clean: pd.DataFrame
    rejected: pd.DataFrame
    group_summary: pd.DataFrame
    summary: dict


def _to_number(column: pd.Series) -> pd.Series:
    """Перетворити текст на числа; текст, який не є числом, стає пропуском."""
    text = column.str.strip().str.replace(",", ".", regex=False)
    return pd.to_numeric(text, errors="coerce").astype(float)


def _is_valid_number(numbers: pd.Series) -> pd.Series:
    """Позначити скінченні невід'ємні числа."""
    return np.isfinite(numbers) & (numbers >= 0)


def clean_records(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Повернути чисту таблицю, відхилені рядки та показники якості."""
    record_id = raw["record_id"].str.strip()
    group = raw["group"].str.strip()

    # Формат перевіряє шаблон, а існування дати в календарі — to_datetime
    date_text = raw["observed_at"].str.strip()
    dates = pd.to_datetime(date_text, format="%Y-%m-%d", errors="coerce")
    valid_date = date_text.str.fullmatch(DATE_PATTERN) & dates.notna()

    # Дозволений пропуск визначається за текстом, до перетворення на число:
    # після перетворення "—" і "abc" вже не відрізнити
    missing_y = raw["y"].str.strip().isin(MISSING_Y)
    x = _to_number(raw["x"])
    y = _to_number(raw["y"])

    checks = [
        (record_id != "", "порожній record_id"),
        (valid_date, "observed_at не є реальною датою у форматі YYYY-MM-DD"),
        (group.isin(GROUPS), "невідома група"),
        (_is_valid_number(x), "x не є скінченним невід'ємним числом"),
        (missing_y | _is_valid_number(y), "y не є скінченним невід'ємним числом"),
    ]
    reason = pd.Series("", index=raw.index, dtype="object")
    for passed, message in checks:
        reason = reason.mask((reason == "") & ~passed, message)

    is_rejected = reason != ""
    rejected = raw.loc[is_rejected, RAW_COLUMNS].assign(reason=reason[is_rejected])

    valid = raw[RAW_COLUMNS].assign(
        record_id=record_id, observed_at=dates, group=group, x=x, y=y
    )[~is_rejected]
    clean = valid.drop_duplicates(subset="record_id", keep="first")

    quality = {
        "raw_count": len(raw),
        "rejected_count": len(rejected),
        "duplicate_count": len(valid) - len(clean),
        "clean_count": len(clean),
        "missing_y_count": int(clean["y"].isna().sum()),
    }
    accounted = (
        quality["rejected_count"] + quality["duplicate_count"] + quality["clean_count"]
    )
    if quality["raw_count"] != accounted:
        raise CalculationError("кількості рядків до і після очищення не збігаються")

    return clean.reset_index(drop=True), rejected.reset_index(drop=True), quality


def summarize_groups(clean: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Обчислити показники кожної групи, відсортовані за назвою групи."""
    # Порівняння пропуску з порогом дає False, тому невідомі y не рахуються
    table = clean.assign(above=clean["y"] >= threshold)
    summary = table.groupby("group", sort=True).agg(
        rows=("record_id", "size"),
        known_y=("y", "count"),
        mean_y=("y", "mean"),
        median_y=("y", "median"),
        above_count=("above", "sum"),
    )
    summary.insert(2, "missing_y", summary["rows"] - summary["known_y"])
    return summary.reset_index()


def describe_y(clean: pd.DataFrame) -> dict:
    """Обчислити середнє та стандартне відхилення (ddof=0) усіх відомих y."""
    values = clean["y"].dropna().to_numpy(dtype=float)
    if values.size == 0:
        return {"mean_y": None, "std_y": None}

    with np.errstate(all="ignore"):
        mean = np.mean(values)
        std = np.std(values, ddof=0)

    if not np.isfinite(mean) or not np.isfinite(std):
        raise CalculationError("середнє або стандартне відхилення y не є скінченним")

    return {"mean_y": float(mean), "std_y": float(std)}


def correlate(table: pd.DataFrame) -> dict:
    """Обчислити коефіцієнт Пірсона для повних пар (x, y) однієї таблиці."""
    # Одна маска для обох стовпців зберігає відповідність значень у парі
    pairs = table[table["x"].notna() & table["y"].notna()]
    count = len(pairs)

    if count < MIN_PAIRS:
        return {"pairs": count, "r": None, "status": "insufficient_data"}

    if pairs["x"].nunique() == 1 or pairs["y"].nunique() == 1:
        return {"pairs": count, "r": None, "status": "constant_input"}

    r = float(stats.pearsonr(pairs["x"].to_numpy(), pairs["y"].to_numpy()).statistic)
    if not np.isfinite(r):
        raise CalculationError("коефіцієнт кореляції не є скінченним")

    return {"pairs": count, "r": r, "status": "ok"}


def analyze(raw: pd.DataFrame, variant: int, threshold: float) -> AnalysisResult:
    """Очистити первинну таблицю та обчислити всі показники звіту."""
    clean, rejected, quality = clean_records(raw)
    if clean.empty:
        raise NoValidRowsError("після очищення не залишилося придатних рядків")

    summary = {
        "variant": variant,
        "threshold": threshold,
        "quality": quality,
        "numpy_summary": describe_y(clean),
        "correlation": {
            "overall": correlate(clean),
            "by_group": {
                name: correlate(table)
                for name, table in clean.groupby("group", sort=True)
            },
        },
    }
    return AnalysisResult(clean, rejected, summarize_groups(clean, threshold), summary)
