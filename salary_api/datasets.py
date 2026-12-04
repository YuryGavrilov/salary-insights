import csv
from functools import cache
from importlib.resources import files
from io import StringIO

REQUIRED_COLUMNS = (
    "job_title",
    "salary_in_usd",
    "work_year",
    "experience_level",
    "remote_ratio",
)

Dataset = list[dict[str, str]]


class DatasetError(ValueError):
    """Загруженный файл не подходит для импорта."""


class MissingColumnsError(DatasetError):
    """В CSV отсутствуют обязательные столбцы."""

    def __init__(self, columns: set[str]) -> None:
        names = ", ".join(sorted(columns))
        super().__init__(f"В CSV не хватает обязательных столбцов {names}.")


def read_dataset(content: bytes) -> Dataset:
    """Проверить структуру CSV и прочитать строки как словари."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DatasetError("Сохраните CSV в кодировке UTF-8.") from error

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    rows: Dataset = []

    try:
        columns = next(reader, [])
        if not columns:
            raise DatasetError("В CSV нет строки заголовков.")

        column_names = set(columns)
        missing_columns = set(REQUIRED_COLUMNS) - column_names
        if missing_columns:
            raise MissingColumnsError(missing_columns)
        if len(column_names) != len(columns):
            raise DatasetError("В заголовке CSV есть повторяющиеся названия столбцов.")

        for values in reader:
            if not values:
                continue
            if len(values) != len(columns):
                raise DatasetError(
                    f"В строке {reader.line_num} ожидается {len(columns)} столбцов. "
                    f"Получено {len(values)}."
                )
            rows.append(dict(zip(columns, values)))
    except csv.Error as error:
        raise DatasetError(f"Ошибка формата CSV около строки {reader.line_num}.") from error

    if not rows:
        raise DatasetError("В CSV нет строк с данными.")

    return rows


@cache
def load_default_dataset() -> Dataset:
    """Прочитать встроенный датасет при первом запросе статистики."""
    csv_file = files("salary_api").joinpath("data", "salaries.csv")
    return read_dataset(csv_file.read_bytes())
