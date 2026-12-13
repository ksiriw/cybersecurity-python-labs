import json
from pathlib import Path

import pandas as pd
import pytest

from labs.lab05 import analysis, main
from labs.lab05.parsing import PageStructureError, parse_page

INPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "variant_01"
OUTPUT_FILES = {"clean.csv", "rejected.csv", "group_summary.csv", "summary.json"}


def make_card(record_id="A-1", date="2026-10-19", group="group-1", x="1", y="10"):
    """Створити HTML однієї картки."""
    return (
        f'<article class="measurement featured" data-id="{record_id}">'
        f'<h2>Назва <span>7</span></h2><time datetime="{date}">Дата</time>'
        f'<span class="group"> {group} </span>'
        f'<span class="x"> {x} </span><span class="y"> {y} </span></article>'
    )


def make_page(*cards):
    """Створити сторінку з числом і карткою поза контейнером."""
    outside = '<aside><span class="y">999999</span></aside>' + make_card("OUTSIDE")
    return f'{outside}<main id="measurements">{"".join(cards)}</main>'


def make_table(*cards):
    """Розібрати картки в первинну таблицю."""
    return pd.DataFrame(parse_page(make_page(*cards), "page_1.html"))


def write_pages(directory, first, second):
    """Записати дві сторінки у вхідний каталог."""
    (directory / "page_1.html").write_text(first, encoding="utf-8")
    (directory / "page_2.html").write_text(second, encoding="utf-8")


def run_main(input_dir, output_dir):
    """Запустити програму з потрібними аргументами."""
    return main.main(["--input-dir", str(input_dir), "--output-dir", str(output_dir)])


# Розбір HTML


def test_only_cards_inside_container_are_parsed():
    records = parse_page(make_page(make_card(y="12,5")), "page_1.html")

    assert records == [
        {
            "source_file": "page_1.html",
            "card_index": 1,
            "record_id": "A-1",
            "observed_at": "2026-10-19",
            "group": "group-1",
            "x": "1",
            "y": "12,5",
        }
    ]


def test_missing_elements_become_empty_strings():
    page = '<main id="measurements"><article class="measurement"></article></main>'
    record = parse_page(page, "page_2.html")[0]

    assert record["card_index"] == 1
    for field in ("record_id", "observed_at", "group", "x", "y"):
        assert record[field] == ""


@pytest.mark.parametrize("page", ["<p>Порожньо</p>", '<main id="measurements"></main>'])
def test_wrong_page_structure_raises(page):
    with pytest.raises(PageStructureError):
        parse_page(page, "page_1.html")


# Очищення


def test_decimal_comma_and_zero_are_numbers():
    clean, _, _ = analysis.clean_records(make_table(make_card(x="0", y="12,5")))

    assert clean.loc[0, "x"] == 0
    assert clean.loc[0, "y"] == pytest.approx(12.5)
    assert clean.loc[0, "observed_at"] == pd.Timestamp("2026-10-19")


@pytest.mark.parametrize("y", ["", "—"])
def test_row_with_missing_y_is_kept(y):
    clean, rejected, quality = analysis.clean_records(make_table(make_card(y=y)))

    assert len(clean) == 1
    assert pd.isna(clean.loc[0, "y"])
    assert rejected.empty
    assert quality["missing_y_count"] == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("record_id", " "),
        ("date", "2026-02-30"),
        ("date", "2026-1-5"),
        ("date", ""),
        ("group", "group-5"),
        ("x", ""),
        ("x", "—"),
        ("x", "-1"),
        ("y", "abc"),
        ("y", "-1"),
        ("y", "nan"),
        ("y", "inf"),
    ],
)
def test_invalid_row_is_rejected_with_reason(field, value):
    clean, rejected, quality = analysis.clean_records(
        make_table(make_card(**{field: value}))
    )

    assert clean.empty
    assert quality["rejected_count"] == 1
    assert rejected.loc[0, "reason"] != ""


def test_rejected_row_keeps_raw_text():
    _, rejected, _ = analysis.clean_records(make_table(make_card(x="-1", y="12,5")))

    assert rejected.loc[0, "x"] == "-1"
    assert rejected.loc[0, "y"] == "12,5"


# Повторення ID


def test_first_valid_record_is_kept():
    table = make_table(
        make_card("A-1", y="abc"), make_card("A-1", y="20"), make_card("A-1", y="30")
    )
    clean, _, quality = analysis.clean_records(table)

    assert clean["y"].tolist() == [20]
    assert clean["card_index"].tolist() == [2]
    assert quality == {
        "raw_count": 3,
        "rejected_count": 1,
        "duplicate_count": 1,
        "clean_count": 1,
        "missing_y_count": 0,
    }


# Обчислення


def test_control_example_from_methodology():
    table = make_table(
        make_card("A-1", x="1", y="10"),
        make_card("A-2", x="2", y="—"),
        make_card("A-3", x="3", y="30"),
    )
    result = analysis.analyze(table, variant=1, threshold=30)

    assert result.group_summary.to_dict("records") == [
        {
            "group": "group-1",
            "rows": 3,
            "known_y": 2,
            "missing_y": 1,
            "mean_y": 20,
            "median_y": 20,
            "above_count": 1,
        }
    ]
    insufficient = {"pairs": 2, "r": None, "status": "insufficient_data"}
    assert result.summary == {
        "variant": 1,
        "threshold": 30,
        "quality": {
            "raw_count": 3,
            "rejected_count": 0,
            "duplicate_count": 0,
            "clean_count": 3,
            "missing_y_count": 1,
        },
        "numpy_summary": {
            "mean_y": pytest.approx(20),
            "std_y": pytest.approx(10),
        },
        "correlation": {
            "overall": insufficient,
            "by_group": {"group-1": insufficient},
        },
    }


def test_opposite_order_gives_minus_one():
    result = analysis.correlate(pd.DataFrame({"x": [1.0, 2, 3], "y": [3.0, 2, 1]}))

    assert result == {"pairs": 3, "r": pytest.approx(-1), "status": "ok"}


@pytest.mark.parametrize(
    ("x", "y"), [([5.0, 5, 5], [1.0, 2, 3]), ([1.0, 2, 3], [5.0, 5, 5])]
)
def test_constant_column_has_no_coefficient(x, y):
    result = analysis.correlate(pd.DataFrame({"x": x, "y": y}))

    assert result == {"pairs": 3, "r": None, "status": "constant_input"}


# Повний запуск


def test_full_run_on_variant_data(tmp_path):
    output_dir = tmp_path / "new" / "run"

    assert run_main(INPUT_DIR, output_dir) == 0
    assert {path.name for path in output_dir.iterdir()} == OUTPUT_FILES

    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["variant"] == 1
    assert summary["threshold"] == 1000
    assert summary["quality"] == {
        "raw_count": 40,
        "rejected_count": 4,
        "duplicate_count": 2,
        "clean_count": 34,
        "missing_y_count": 2,
    }
    assert summary["correlation"]["overall"]["pairs"] == 32
    assert summary["correlation"]["by_group"]["group-4"] == {
        "pairs": 8,
        "r": None,
        "status": "constant_input",
    }

    groups = pd.read_csv(output_dir / "group_summary.csv")
    assert groups["rows"].tolist() == [9, 9, 8, 8]
    assert groups["known_y"].tolist() == [8, 8, 8, 8]

    rejected = pd.read_csv(output_dir / "rejected.csv", keep_default_na=False)
    assert rejected["card_index"].tolist() == [17, 18, 19, 20]


def test_all_y_missing_is_not_an_error(tmp_path):
    write_pages(
        tmp_path, make_page(make_card("A-1", y="")), make_page(make_card("A-2", y="—"))
    )
    output_dir = tmp_path / "results"

    assert run_main(tmp_path, output_dir) == 0

    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["numpy_summary"] == {"mean_y": None, "std_y": None}
    assert summary["correlation"]["overall"]["status"] == "insufficient_data"

    lines = (output_dir / "group_summary.csv").read_text(encoding="utf-8").splitlines()
    assert lines[1] == "group-1,2,0,2,,,0"
    header = (output_dir / "rejected.csv").read_text(encoding="utf-8").strip()
    assert header == "source_file,card_index,record_id,observed_at,group,x,y,reason"


# Помилки запуску


def test_non_empty_output_dir_is_not_changed(tmp_path, capsys):
    old_file = tmp_path / "old.txt"
    old_file.write_text("old", encoding="utf-8")

    assert run_main(INPUT_DIR, tmp_path) == 1
    assert [path.name for path in tmp_path.iterdir()] == ["old.txt"]
    assert "непорожній" in capsys.readouterr().err


def test_missing_page_is_reported(tmp_path, capsys):
    assert run_main(tmp_path, tmp_path / "results") == 1
    assert "page_1.html не знайдено" in capsys.readouterr().err


def test_wrong_encoding_is_reported(tmp_path, capsys):
    (tmp_path / "page_1.html").write_bytes("Каталог".encode("cp1251"))

    assert run_main(tmp_path, tmp_path / "results") == 1
    assert "UTF-8" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("second_page", "message"),
    [
        ("<p>Немає контейнера</p>", "структура"),
        (make_page(make_card("A-2", x="abc")), "придатних рядків"),
        (
            make_page(make_card("A-2", y="1e308"), make_card("A-3", y="1e308")),
            "помилка обчислення",
        ),
    ],
)
def test_bad_data_creates_no_files(tmp_path, capsys, second_page, message):
    write_pages(tmp_path, make_page(make_card("A-1", x="abc")), second_page)
    output_dir = tmp_path / "results"

    assert run_main(tmp_path, output_dir) == 1
    assert not output_dir.exists()
    assert message in capsys.readouterr().err


def test_write_error_reports_incomplete_result(tmp_path, capsys, monkeypatch):
    def fail(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(pd.DataFrame, "to_csv", fail)

    assert run_main(INPUT_DIR, tmp_path / "results") == 1
    captured = capsys.readouterr()
    assert "результат неповний" in captured.err
    assert captured.out == ""
