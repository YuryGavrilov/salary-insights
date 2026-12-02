from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from salary_api.datasets import REQUIRED_COLUMNS, DatasetError, read_dataset
from salary_api.main import app

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
HEADER = ",".join(REQUIRED_COLUMNS).encode("utf-8") + b"\n"


def test_uploads_valid_csv() -> None:
    sample = EXAMPLES / "salaries.csv"
    with TestClient(app) as client:
        response = client.post(
            "/datasets",
            files={"file": (sample.name, sample.read_bytes(), "text/csv")},
        )

    assert response.status_code == 201
    assert response.json()["rows"] == 3
    dataset_id = UUID(response.json()["dataset_id"])
    assert dataset_id.version == 4


def test_reports_missing_salary_column() -> None:
    sample = EXAMPLES / "missing_salary.csv"
    with TestClient(app) as client:
        response = client.post(
            "/datasets",
            files={"file": (sample.name, sample.read_bytes(), "text/csv")},
        )

    assert response.status_code == 400
    assert response.json() == {
        "detail": "В CSV не хватает обязательных столбцов salary_in_usd."
    }


def test_preserves_extra_columns_in_utf8_csv_with_bom() -> None:
    content = (
        HEADER.decode().rstrip("\n")
        + ',company_location\r\n"Аналитик, BI",72000,2025,EN,100,US\r\n'
    ).encode("utf-8-sig")

    [row] = read_dataset(content)

    assert row["job_title"] == "Аналитик, BI"
    assert row["company_location"] == "US"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "нет строки заголовков"),
        (HEADER, "нет строк с данными"),
        (HEADER + b"Data Analyst,72000\n", "В строке 2 ожидается 5 столбцов"),
        (HEADER + b'"Data Analyst,72000\n', "Ошибка формата CSV"),
        (b"\xff", "кодировке UTF-8"),
    ],
)
def test_rejects_invalid_csv_format(content: bytes, message: str) -> None:
    with pytest.raises(DatasetError, match=message):
        read_dataset(content)
