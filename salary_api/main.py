from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pandas import Series
from pydantic import BaseModel

from salary_api.datasets import Dataset, DatasetError, load_default_dataset, read_dataset
from salary_api.profiles import Profile, get_profile
from salary_api.profiles import router as profiles_router
from salary_api.report import iter_salary_report
from salary_api.settings_store import SettingsError
from salary_api.stats import (
    EmptySalaryDataError,
    SalaryEstimate,
    estimate_salary,
    select_salary_amounts,
)
from salary_api.title_rules import get_title_aliases, resolve_title
from salary_api.title_rules import router as title_rules_router

app = FastAPI(title="Data & AI Salary API", version="0.2.0")
app.include_router(profiles_router)
app.include_router(title_rules_router)
datasets: dict[UUID, Dataset] = {}
SALARY_RESPONSES: dict[int | str, dict[str, str]] = {
    404: {"description": "Датасет или профиль с указанным ID не найден"},
    422: {"description": "Некорректный параметр или невозможен расчёт"},
}


@dataclass(frozen=True)
class SalarySample:
    salaries: Series
    profile: Profile | None
    dataset_id: UUID | None
    year: int | None
    title: str | None
    experience_level: str | None
    remote_ratio: int | None


@app.exception_handler(SettingsError)
def handle_settings_error(_request: Request, error: SettingsError) -> JSONResponse:
    return JSONResponse(status_code=error.status_code, content={"detail": str(error)})


class DatasetUpload(BaseModel):
    dataset_id: UUID
    rows: int


class MedianSalary(BaseModel):
    median_salary_usd: float
    rows_used: int


class JobTitleMedian(BaseModel):
    title: str
    median_salary_usd: float | None
    rows_used: int


class SalaryUnits(BaseModel):
    currency: str
    period: Literal["year", "month"]


class ProfiledMedianSalary(SalaryUnits):
    median_salary: float | None
    rows_used: int


class ProfiledSalaryEstimate(SalaryEstimate, SalaryUnits):
    """Зарплатная вилка в единицах выбранного профиля."""


class ProfiledJobTitleMedian(ProfiledMedianSalary):
    title: str


@app.post(
    "/datasets",
    status_code=201,
    summary="Загрузить CSV с зарплатами",
    responses={400: {"description": "Неверная структура CSV или кодировка файла"}},
)
def upload_dataset(file: UploadFile) -> DatasetUpload:
    """Прочитать CSV, сохранить его в памяти и вернуть ID и число записей."""
    try:
        rows = read_dataset(file.file.read())
    except DatasetError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    dataset_id = uuid4()
    datasets[dataset_id] = rows
    return DatasetUpload(dataset_id=dataset_id, rows=len(rows))


def get_dataset(dataset_id: UUID | None) -> Dataset:
    dataset = load_default_dataset() if dataset_id is None else datasets.get(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Датасет с таким ID не найден.")
    return dataset


def get_selected_profile(profile_id: str | None = None) -> Profile | None:
    return get_profile(profile_id) if profile_id is not None else None


def get_salary_sample(
    profile: Annotated[Profile | None, Depends(get_selected_profile)],
    dataset_id: UUID | None = None,
    year: int | None = None,
    title: str | None = None,
    experience_level: str | None = None,
    remote_ratio: Annotated[int | None, Query(ge=0, le=100)] = None,
) -> SalarySample:
    """Получить зарплаты и настройки, применённые к выборке."""
    dataset = get_dataset(dataset_id)
    title_aliases = get_title_aliases() if title and title.strip() else None

    try:
        salaries = select_salary_amounts(
            dataset,
            year=year,
            title=title,
            experience_level=experience_level,
            remote_ratio=remote_ratio,
            profile=profile,
            title_aliases=title_aliases,
        )
    except EmptySalaryDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return SalarySample(
        salaries=salaries,
        profile=profile,
        dataset_id=dataset_id,
        year=year,
        title=title,
        experience_level=experience_level,
        remote_ratio=remote_ratio,
    )


@app.get(
    "/stats/median",
    summary="Получить медиану зарплат",
    responses=SALARY_RESPONSES,
)
def salary_median(
    sample: Annotated[SalarySample, Depends(get_salary_sample)],
) -> ProfiledMedianSalary | MedianSalary:
    """Посчитать медиану по записям, которые соответствуют фильтрам."""
    salaries, profile = sample.salaries, sample.profile
    median = float(salaries.quantile(0.5))
    if profile is None:
        return MedianSalary(median_salary_usd=median, rows_used=len(salaries))
    return ProfiledMedianSalary(
        median_salary=median,
        rows_used=len(salaries),
        currency=profile.currency,
        period=profile.period,
    )


@app.get(
    "/estimate",
    summary="Получить зарплатную вилку",
    responses=SALARY_RESPONSES,
)
def salary_estimate(
    sample: Annotated[SalarySample, Depends(get_salary_sample)],
) -> ProfiledSalaryEstimate | SalaryEstimate:
    """Посчитать 25-й, 50-й и 75-й процентили зарплат."""
    estimate = estimate_salary(sample.salaries)
    profile = sample.profile
    if profile is None:
        return estimate
    return ProfiledSalaryEstimate(
        **estimate.model_dump(), currency=profile.currency, period=profile.period
    )


@app.get(
    "/report",
    summary="Скачать отчёт по зарплатам",
    response_class=StreamingResponse,
    responses={
        **SALARY_RESPONSES,
        200: {
            "description": "Отчёт в формате Markdown",
            "content": {"text/markdown": {"schema": {"type": "string", "format": "binary"}}},
        },
    },
)
def download_salary_report(
    sample: Annotated[SalarySample, Depends(get_salary_sample)],
) -> StreamingResponse:
    """Скачать результаты расчёта с фильтрами и единицами измерения."""
    profile = sample.profile
    details = {
        "Датасет": str(sample.dataset_id or "aijobs.net (встроенный)"),
        "Должность": (sample.title or "").strip() or "Все должности",
        "Год": "Все годы" if sample.year is None else str(sample.year),
        "Уровень опыта": (sample.experience_level or "").strip().upper() or "Любой",
        "Удалённая работа": "Любая" if sample.remote_ratio is None else f"{sample.remote_ratio}%",
        "Профиль": profile.name if profile else "Стандартный расчёт",
        "Валюта": profile.currency if profile else "USD",
        "Период": "Месяц" if profile and profile.period == "month" else "Год",
    }
    return StreamingResponse(
        iter_salary_report(details, estimate_salary(sample.salaries)),
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="salary-report.md"'},
    )


@app.get(
    "/stats/compare",
    summary="Сравнить медианы зарплат по должностям",
    responses={
        404: SALARY_RESPONSES[404],
        422: SALARY_RESPONSES[422],
    },
)
def compare_job_titles(
    titles: Annotated[
        list[str],
        Query(min_length=2, max_length=3, description="Две или три должности"),
    ],
    profile: Annotated[Profile | None, Depends(get_selected_profile)],
    dataset_id: UUID | None = None,
    year: int | None = None,
    experience_level: str | None = None,
    remote_ratio: Annotated[int | None, Query(ge=0, le=100)] = None,
) -> list[ProfiledJobTitleMedian | JobTitleMedian]:
    """Посчитать медиану отдельно для каждой должности с общими фильтрами."""
    selected_titles = [title.strip() for title in titles]
    title_aliases = get_title_aliases()
    unique_titles = {resolve_title(title, title_aliases) for title in selected_titles}
    if "" in unique_titles or len(unique_titles) != len(selected_titles):
        raise HTTPException(
            status_code=422,
            detail=(
                "Укажите две или три разные должности с непустыми названиями. "
                "Связанные правилами названия считаются одной должностью."
            ),
        )

    dataset = get_dataset(dataset_id)
    results: list[ProfiledJobTitleMedian | JobTitleMedian] = []
    for title in selected_titles:
        median: float | None
        try:
            salaries = select_salary_amounts(
                dataset,
                title=title,
                year=year,
                experience_level=experience_level,
                remote_ratio=remote_ratio,
                profile=profile,
                title_aliases=title_aliases,
            )
        except EmptySalaryDataError:
            median, rows_used = None, 0
        else:
            median, rows_used = float(salaries.quantile(0.5)), len(salaries)

        if profile is None:
            results.append(
                JobTitleMedian(title=title, median_salary_usd=median, rows_used=rows_used)
            )
        else:
            results.append(
                ProfiledJobTitleMedian(
                    title=title,
                    median_salary=median,
                    rows_used=rows_used,
                    currency=profile.currency,
                    period=profile.period,
                )
            )

    return results
