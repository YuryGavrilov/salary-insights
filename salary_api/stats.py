import pandas as pd

from salary_api.datasets import Dataset


class EmptySalaryDataError(ValueError):
    """В датасете нет зарплат для расчёта."""


def calculate_median_salary(
    dataset: Dataset, *, year: int | None = None
) -> tuple[float, int]:
    """Вернуть медиану зарплат в долларах и количество учтённых строк."""
    if year is not None:
        selected_year = str(year)
        dataset = [row for row in dataset if row["work_year"].strip() == selected_year]
        if not dataset:
            raise EmptySalaryDataError(f"В датасете нет записей за {year} год.")

    salaries = pd.Series([row["salary_in_usd"] for row in dataset], dtype="string")
    amounts = pd.to_numeric(salaries, errors="coerce")
    valid_amounts = amounts[(amounts > 0) & (amounts < float("inf"))]

    if valid_amounts.empty:
        raise EmptySalaryDataError("В датасете нет положительных числовых зарплат.")

    return float(valid_amounts.quantile(0.5)), len(valid_amounts)
