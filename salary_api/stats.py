import pandas as pd

from salary_api.datasets import Dataset


class EmptySalaryDataError(ValueError):
    """В датасете нет зарплат для расчёта."""


def calculate_median_salary(
    dataset: Dataset,
    *,
    year: int | None = None,
    title: str | None = None,
    experience_level: str | None = None,
    remote_ratio: int | None = None,
) -> tuple[float, int]:
    """Вернуть медиану зарплат в долларах и количество учтённых строк."""
    if year is not None:
        selected_year = str(year)
        dataset = [row for row in dataset if row["work_year"].strip() == selected_year]
        if not dataset:
            raise EmptySalaryDataError(f"В датасете нет записей за {year} год.")

    selected_title = (title or "").strip()
    if selected_title:
        title_key = selected_title.casefold()
        dataset = [
            row for row in dataset if row["job_title"].strip().casefold() == title_key
        ]
        if not dataset:
            raise EmptySalaryDataError(
                f"В выборке нет записей по должности «{selected_title}»."
            )

    selected_level = (experience_level or "").strip().upper()
    if selected_level:
        dataset = [
            row for row in dataset
            if row["experience_level"].strip().upper() == selected_level
        ]
        if not dataset:
            raise EmptySalaryDataError(
                f"В выборке нет записей с уровнем опыта «{selected_level}»."
            )

    if remote_ratio is not None:
        ratios = pd.to_numeric(
            pd.Series([row["remote_ratio"] for row in dataset], dtype="string"),
            errors="coerce",
        )
        matches = ratios.eq(remote_ratio).fillna(False)
        dataset = [
            row for row, matches_ratio in zip(dataset, matches, strict=True)
            if matches_ratio
        ]
        if not dataset:
            raise EmptySalaryDataError(
                f"В выборке нет записей с долей удалённой работы {remote_ratio}%."
            )

    salaries = pd.Series([row["salary_in_usd"] for row in dataset], dtype="string")
    amounts = pd.to_numeric(salaries, errors="coerce")
    valid_amounts = amounts[(amounts > 0) & (amounts < float("inf"))]

    if valid_amounts.empty:
        raise EmptySalaryDataError("В датасете нет положительных числовых зарплат.")

    return float(valid_amounts.quantile(0.5)), len(valid_amounts)
