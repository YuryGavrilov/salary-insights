from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from pandas import Series
from pydantic import BaseModel

from salary_api.datasets import Dataset, DatasetError, load_default_dataset, read_dataset
from salary_api.profiles import ProfileError, router as profiles_router
from salary_api.stats import EmptySalaryDataError, select_salary_amounts

app = FastAPI(title="Data & AI Salary API", version="0.2.0")
app.include_router(profiles_router)
datasets: dict[UUID, Dataset] = {}
SALARY_RESPONSES: dict[int | str, dict[str, str]] = {
    404: {"description": "Датасет с указанным ID не найден"},
    422: {"description": "Некорректный параметр или нет зарплат для расчёта"},
}


@app.exception_handler(ProfileError)
def handle_profile_error(_request: Request, error: ProfileError) -> JSONResponse:
    return JSONResponse(status_code=error.status_code, content={"detail": str(error)})


class DatasetUpload(BaseModel):
    dataset_id: UUID
    rows: int


class MedianSalary(BaseModel):
    median_salary_usd: float
    rows_used: int


class SalaryEstimate(BaseModel):
    p25: float
    median: float
    p75: float
    rows_used: int


class JobTitleMedian(BaseModel):
    title: str
    median_salary_usd: float | None
    rows_used: int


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


def get_salary_amounts(
    dataset_id: UUID | None = None,
    year: int | None = None,
    title: str | None = None,
    experience_level: str | None = None,
    remote_ratio: Annotated[int | None, Query(ge=0, le=100)] = None,
) -> Series:
    """Получить зарплаты по выбранному датасету и фильтрам."""
    dataset = get_dataset(dataset_id)

    try:
        return select_salary_amounts(
            dataset,
            year=year,
            title=title,
            experience_level=experience_level,
            remote_ratio=remote_ratio,
        )
    except EmptySalaryDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get(
    "/stats/median",
    summary="Получить медиану зарплат в долларах",
    responses=SALARY_RESPONSES,
)
def salary_median(salaries: Annotated[Series, Depends(get_salary_amounts)]) -> MedianSalary:
    """Посчитать медиану по записям, которые соответствуют фильтрам."""
    return MedianSalary(
        median_salary_usd=float(salaries.quantile(0.5)),
        rows_used=len(salaries),
    )


@app.get(
    "/estimate",
    summary="Получить зарплатную вилку в долларах",
    responses=SALARY_RESPONSES,
)
def salary_estimate(salaries: Annotated[Series, Depends(get_salary_amounts)]) -> SalaryEstimate:
    """Посчитать 25-й, 50-й и 75-й процентили зарплат."""
    quartiles = salaries.quantile([0.25, 0.5, 0.75])
    return SalaryEstimate(
        p25=float(quartiles.at[0.25]),
        median=float(quartiles.at[0.5]),
        p75=float(quartiles.at[0.75]),
        rows_used=len(salaries),
    )


@app.get(
    "/stats/compare",
    summary="Сравнить медианы зарплат по должностям",
    responses={
        404: SALARY_RESPONSES[404],
        422: {"description": "Некорректные параметры сравнения"},
    },
)
def compare_job_titles(
    titles: Annotated[
        list[str],
        Query(min_length=2, max_length=3, description="Две или три должности"),
    ],
    dataset_id: UUID | None = None,
    year: int | None = None,
    experience_level: str | None = None,
    remote_ratio: Annotated[int | None, Query(ge=0, le=100)] = None,
) -> list[JobTitleMedian]:
    """Посчитать медиану отдельно для каждой должности с общими фильтрами."""
    selected_titles = [title.strip() for title in titles]
    unique_titles = {title.casefold() for title in selected_titles}
    if "" in unique_titles or len(unique_titles) != len(selected_titles):
        raise HTTPException(
            status_code=422,
            detail="Укажите две или три разные должности с непустыми названиями.",
        )

    dataset = get_dataset(dataset_id)
    results: list[JobTitleMedian] = []
    for title in selected_titles:
        median: float | None
        try:
            salaries = select_salary_amounts(
                dataset,
                title=title,
                year=year,
                experience_level=experience_level,
                remote_ratio=remote_ratio,
            )
        except EmptySalaryDataError:
            median, rows_used = None, 0
        else:
            median, rows_used = float(salaries.quantile(0.5)), len(salaries)

        results.append(
            JobTitleMedian(title=title, median_salary_usd=median, rows_used=rows_used)
        )

    return results
