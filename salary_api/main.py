from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, UploadFile
from pydantic import BaseModel

from salary_api.datasets import Dataset, DatasetError, load_default_dataset, read_dataset
from salary_api.stats import EmptySalaryDataError, calculate_median_salary

app = FastAPI(title="Data & AI Salary API", version="0.2.0")
datasets: dict[UUID, Dataset] = {}


class DatasetUpload(BaseModel):
    dataset_id: UUID
    rows: int


class MedianSalary(BaseModel):
    median_salary_usd: float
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


@app.get(
    "/stats/median",
    summary="Получить медиану зарплат в долларах",
    responses={
        404: {"description": "Датасет с указанным ID не найден"},
        422: {"description": "Некорректный параметр или нет зарплат для расчёта"},
    },
)
def salary_median(
    dataset_id: UUID | None = None,
    year: int | None = None,
    title: str | None = None,
    experience_level: str | None = None,
    remote_ratio: Annotated[int | None, Query(ge=0, le=100)] = None,
) -> MedianSalary:
    """Посчитать медиану по записям, которые соответствуют фильтрам."""
    dataset = load_default_dataset() if dataset_id is None else datasets.get(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Датасет с таким ID не найден.")

    try:
        median, rows_used = calculate_median_salary(
            dataset,
            year=year,
            title=title,
            experience_level=experience_level,
            remote_ratio=remote_ratio,
        )
    except EmptySalaryDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return MedianSalary(median_salary_usd=median, rows_used=rows_used)
