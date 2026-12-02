from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel

from salary_api.datasets import Dataset, DatasetError, read_dataset

app = FastAPI(title="Data & AI Salary API", version="0.1.0")
datasets: dict[UUID, Dataset] = {}


class DatasetUpload(BaseModel):
    dataset_id: UUID
    rows: int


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
