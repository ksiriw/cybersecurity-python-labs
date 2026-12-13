import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from labs.lab05.analysis import (
    AnalysisResult,
    CalculationError,
    NoValidRowsError,
    analyze,
)
from labs.lab05.parsing import PageStructureError, parse_page
from shared.student import VARIANT_NUMBER

PAGE_NAMES = ("page_1.html", "page_2.html")

# Поріг T для y. Варіант 1: каталог товарів, x — маса (г), y — ціна (грн)
THRESHOLDS = {1: 1000}


class RunError(Exception):
    """Помилка запуску з поясненням для користувача."""


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Розібрати аргументи командного рядка."""
    parser = argparse.ArgumentParser(
        description="Аналіз даних із двох HTML-сторінок навчального каталогу"
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        required=True,
        help="Каталог із файлами page_1.html і page_2.html",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Новий або порожній каталог для результатів",
    )
    return parser.parse_args(argv)


def read_records(input_dir: Path) -> pd.DataFrame:
    """Прочитати обидві сторінки та об'єднати їхні записи в одну таблицю."""
    records = []
    for name in PAGE_NAMES:
        path = input_dir / name
        try:
            records.extend(parse_page(path.read_text(encoding="utf-8"), name))
        except FileNotFoundError as error:
            raise RunError(f"файл {path} не знайдено") from error
        except UnicodeDecodeError as error:
            raise RunError(f"файл {path} не є текстом у кодуванні UTF-8") from error
        except PageStructureError as error:
            raise RunError(f"неправильна структура сторінки {path}: {error}") from error
        except OSError as error:
            raise RunError(f"не вдалося прочитати файл {path}") from error

    return pd.DataFrame(records)


def check_output_dir(output_dir: Path) -> None:
    """Переконатися, що каталог результатів новий або порожній."""
    try:
        if output_dir.exists() and any(output_dir.iterdir()):
            raise RunError(
                f"каталог {output_dir} непорожній, виберіть новий або порожній"
            )
    except OSError as error:
        raise RunError(f"{output_dir} не можна використати як каталог") from error


def write_results(result: AnalysisResult, output_dir: Path) -> None:
    """Записати чотири вихідні файли."""
    # JSON готується до запису файлів: allow_nan=False відхиляє NaN
    summary_text = json.dumps(
        result.summary, ensure_ascii=False, indent=2, allow_nan=False
    )
    tables = {
        "clean.csv": result.clean,
        "rejected.csv": result.rejected,
        "group_summary.csv": result.group_summary,
    }

    path = output_dir
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, table in tables.items():
            path = output_dir / name
            table.to_csv(path, index=False, encoding="utf-8", date_format="%Y-%m-%d")

        path = output_dir / "summary.json"
        path.write_text(summary_text + "\n", encoding="utf-8")
    except OSError as error:
        raise RunError(f"не вдалося записати {path}, результат неповний") from error


def run(input_dir: Path, output_dir: Path) -> dict:
    """Виконати всі кроки та повернути показники якості."""
    if VARIANT_NUMBER not in THRESHOLDS:
        raise RunError(f"для варіанта {VARIANT_NUMBER} немає налаштувань")

    check_output_dir(output_dir)
    raw = read_records(input_dir)
    try:
        result = analyze(raw, VARIANT_NUMBER, THRESHOLDS[VARIANT_NUMBER])
    except NoValidRowsError as error:
        raise RunError(f"{input_dir}: {error}") from error
    except CalculationError as error:
        raise RunError(f"помилка обчислення для {input_dir}: {error}") from error

    write_results(result, output_dir)
    return result.summary["quality"]


def main(argv: list[str] | None = None) -> int:
    """Запустити програму та повернути код завершення."""
    args = parse_args(argv)
    try:
        quality = run(args.input_dir, args.output_dir)
    except RunError as error:
        print(f"Помилка: {error}", file=sys.stderr)
        return 1

    print(f"Готово: результати записано в {args.output_dir}")
    print(
        f"Карток: {quality['raw_count']}, "
        f"відхилено: {quality['rejected_count']}, "
        f"дублікатів: {quality['duplicate_count']}, "
        f"чистих рядків: {quality['clean_count']}, "
        f"з них без y: {quality['missing_y_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
