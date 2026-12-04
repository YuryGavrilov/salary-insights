from uuid import uuid4

from fastapi.testclient import TestClient

from salary_api.datasets import REQUIRED_COLUMNS
from salary_api.main import app


def upload_salaries(client: TestClient, salaries: list[str]) -> str:
    columns = ",".join(REQUIRED_COLUMNS)
    rows = [f"Data Analyst,{salary},2025,EN,100" for salary in salaries]
    csv_content = "\n".join([columns, *rows]).encode("utf-8")
    response = client.post(
        "/datasets",
        files={"file": ("salaries.csv", csv_content, "text/csv")},
    )
    assert response.status_code == 201
    return str(response.json()["dataset_id"])


def test_median_for_default_dataset() -> None:
    with TestClient(app) as client:
        response = client.get("/stats/median")

    assert response.status_code == 200
    assert response.json() == {"median_salary_usd": 146_100.0, "rows_used": 151_445}


def test_median_uses_numeric_salaries_from_uploaded_csv() -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["100", "301", "", "N/A", "-5", "0", "inf"])
        response = client.get("/stats/median", params={"dataset_id": dataset_id})

    assert response.status_code == 200
    assert response.json() == {"median_salary_usd": 200.5, "rows_used": 2}


def test_unknown_dataset_returns_404() -> None:
    with TestClient(app) as client:
        response = client.get("/stats/median", params={"dataset_id": str(uuid4())})

    assert response.status_code == 404


def test_dataset_without_valid_salaries_returns_422() -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["N/A", "0"])
        response = client.get("/stats/median", params={"dataset_id": dataset_id})

    assert response.status_code == 422
    assert response.json() == {
        "detail": "В датасете нет положительных числовых зарплат."
    }
