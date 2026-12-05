from collections.abc import Mapping
from math import isfinite

import pandas as pd
from pydantic import BaseModel

from salary_api.datasets import Dataset
from salary_api.profiles import ProfileCalculationError, ProfileSettings
from salary_api.title_rules import resolve_title


class EmptySalaryDataError(ValueError):
    """В датасете нет зарплат для расчёта."""


class SalaryEstimate(BaseModel):
    p25: float
    median: float
    p75: float
    rows_used: int


def estimate_salary(salaries: pd.Series) -> SalaryEstimate:
    quartiles = salaries.quantile([0.25, 0.5, 0.75])
    return SalaryEstimate(
        p25=float(quartiles.at[0.25]),
        median=float(quartiles.at[0.5]),
        p75=float(quartiles.at[0.75]),
        rows_used=len(salaries),
    )


def apply_profile(salaries: pd.Series, profile: ProfileSettings) -> pd.Series:
    """Очистить выборку и пересчитать зарплаты по настройкам профиля."""
    if profile.outlier_k is not None:
        quartiles = salaries.quantile([0.25, 0.75])
        p25 = float(quartiles.at[0.25])
        p75 = float(quartiles.at[0.75])
        margin = profile.outlier_k * (p75 - p25)
        salaries = salaries[salaries.between(p25 - margin, p75 + margin)]

    if len(salaries) < profile.min_group_size:
        raise EmptySalaryDataError(
            f"Минимум записей для профиля {profile.min_group_size}, "
            f"после фильтрации осталось {len(salaries)}."
        )

    factor = profile.exchange_rate * (1 - profile.tax_rate)
    if profile.period == "month":
        factor /= 12
    if not isfinite(float(salaries.max()) * factor):
        raise ProfileCalculationError(
            "Курс профиля даёт слишком большую сумму для расчёта."
        )

    return salaries * factor


def select_salary_amounts(
    dataset: Dataset,
    *,
    year: int | None = None,
    title: str | None = None,
    experience_level: str | None = None,
    remote_ratio: int | None = None,
    profile: ProfileSettings | None = None,
    title_aliases: Mapping[str, str] | None = None,
) -> pd.Series:
    """Отобрать положительные конечные зарплаты по заданным фильтрам."""
    if year is not None:
        selected_year = str(year)
        dataset = [row for row in dataset if row["work_year"].strip() == selected_year]
        if not dataset:
            raise EmptySalaryDataError(f"В датасете нет записей за {year} год.")

    selected_title = (title or "").strip()
    if selected_title:
        aliases = title_aliases or {}
        title_key = resolve_title(selected_title, aliases)
        dataset = [
            row for row in dataset
            if resolve_title(row["job_title"], aliases) == title_key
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

    if profile is not None:
        return apply_profile(valid_amounts, profile)

    return valid_amounts
