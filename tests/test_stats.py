from pathlib import Path
from uuid import uuid4

import pytest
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


def test_estimate_calculates_quartiles_for_the_same_sample_as_median() -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["100", "200", "300", "400", "0", "N/A"])
        median_response = client.get("/stats/median", params={"dataset_id": dataset_id})
        estimate_response = client.get("/estimate", params={"dataset_id": dataset_id})

    assert median_response.status_code == 200
    assert estimate_response.status_code == 200
    assert median_response.json() == {"median_salary_usd": 250.0, "rows_used": 4}
    assert estimate_response.json() == {
        "p25": 175.0,
        "median": 250.0,
        "p75": 325.0,
        "rows_used": 4,
    }


def test_median_filters_uploaded_csv_by_year() -> None:
    sample = Path(__file__).resolve().parents[1] / "examples" / "salaries.csv"
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": (sample.name, sample.read_bytes(), "text/csv")},
        )
        assert upload.status_code == 201
        response = client.get(
            "/stats/median",
            params={"dataset_id": upload.json()["dataset_id"], "year": 2025},
        )

    assert response.status_code == 200
    assert response.json() == {"median_salary_usd": 82_000.0, "rows_used": 2}


def test_year_without_records_returns_422() -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["100"])
        response = client.get("/stats/median", params={"dataset_id": dataset_id, "year": 2024})

    assert response.status_code == 422
    assert response.json() == {"detail": "В датасете нет записей за 2024 год."}


def test_median_filters_uploaded_csv_by_title_and_year() -> None:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        "Data Analyst,72000,2025,EN,100",
        " data analyst ,92000,2025,MI,50",
        "Data Analyst,110000,2024,SE,0",
        "Senior Data Analyst,160000,2025,SE,0",
    ]
    csv_content = "\n".join(rows).encode("utf-8")
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("salaries.csv", csv_content, "text/csv")},
        )
        assert upload.status_code == 201
        response = client.get(
            "/stats/median",
            params={
                "dataset_id": upload.json()["dataset_id"],
                "year": 2025,
                "title": " DATA ANALYST ",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"median_salary_usd": 82_000.0, "rows_used": 2}


def test_title_without_records_returns_422() -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["100"])
        response = client.get(
            "/stats/median", params={"dataset_id": dataset_id, "title": "ML Engineer"}
        )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "В выборке нет записей по должности «ML Engineer»."
    }


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        ("/stats/median", {"median_salary_usd": 92_000.0, "rows_used": 1}),
        ("/estimate", {"p25": 92_000.0, "median": 92_000.0, "p75": 92_000.0, "rows_used": 1}),
    ],
)
def test_statistics_filter_by_experience_and_remote_ratio(
    endpoint: str, expected: dict[str, float | int]
) -> None:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        "Data Analyst,72000,2025,EN,0",
        "Data Analyst,92000,2025, se ,0.0",
        "Data Analyst,110000,2025,SE,100",
        "Data Analyst,120000,2025,SE,",
        "Data Analyst,130000,2024,SE,0",
        "ML Engineer,140000,2025,SE,0",
    ]
    csv_content = "\n".join(rows).encode("utf-8")
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("salaries.csv", csv_content, "text/csv")},
        )
        assert upload.status_code == 201
        response = client.get(
            endpoint,
            params={
                "dataset_id": upload.json()["dataset_id"],
                "title": "Data Analyst",
                "year": 2025,
                "experience_level": " se ",
                "remote_ratio": 0,
            },
        )

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.parametrize(
    ("filters", "detail"),
    [
        ({"experience_level": "SE"}, "В выборке нет записей с уровнем опыта «SE»."),
        ({"remote_ratio": 0}, "В выборке нет записей с долей удалённой работы 0%."),
    ],
)
def test_experience_or_remote_filter_without_records_returns_422(
    filters: dict[str, int | str], detail: str
) -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["100"])
        response = client.get("/stats/median", params={"dataset_id": dataset_id, **filters})

    assert response.status_code == 422
    assert response.json() == {"detail": detail}


def test_remote_ratio_outside_percentage_returns_422() -> None:
    with TestClient(app) as client:
        response = client.get("/stats/median", params={"remote_ratio": 101})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "remote_ratio"]


@pytest.mark.parametrize("endpoint", ["/stats/median", "/estimate"])
def test_unknown_dataset_returns_404(endpoint: str) -> None:
    with TestClient(app) as client:
        response = client.get(endpoint, params={"dataset_id": str(uuid4())})

    assert response.status_code == 404


@pytest.mark.parametrize("endpoint", ["/stats/median", "/estimate"])
def test_dataset_without_valid_salaries_returns_422(endpoint: str) -> None:
    with TestClient(app) as client:
        dataset_id = upload_salaries(client, ["N/A", "0"])
        response = client.get(endpoint, params={"dataset_id": dataset_id})

    assert response.status_code == 422
    assert response.json() == {
        "detail": "В датасете нет положительных числовых зарплат."
    }


def test_compare_applies_shared_filters_and_keeps_requested_order() -> None:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        "Data Analyst,100,2025,EN,100",
        "Data Analyst,300,2025,EN,100",
        "Data Analyst,500,2024,EN,100",
        "ML Engineer,400,2025,EN,100",
        "ML Engineer,700,2025,SE,100",
        "ML Engineer,900,2025,EN,0",
    ]
    csv_content = "\n".join(rows).encode("utf-8")
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("salaries.csv", csv_content, "text/csv")},
        )
        assert upload.status_code == 201
        response = client.get(
            "/stats/compare",
            params={
                "dataset_id": upload.json()["dataset_id"],
                "titles": [" ML Engineer ", "DATA ANALYST", "Data Engineer"],
                "year": 2025,
                "experience_level": "EN",
                "remote_ratio": 100,
            },
        )

    assert response.status_code == 200
    assert response.json() == [
        {"title": "ML Engineer", "median_salary_usd": 400.0, "rows_used": 1},
        {"title": "DATA ANALYST", "median_salary_usd": 200.0, "rows_used": 2},
        {"title": "Data Engineer", "median_salary_usd": None, "rows_used": 0},
    ]


@pytest.mark.parametrize(
    "titles",
    [
        ["Data Analyst"],
        ["Data Analyst", "Data Scientist", "ML Engineer", "Data Engineer"],
        ["Data Analyst", " data analyst "],
        ["Data Analyst", " "],
    ],
)
def test_compare_rejects_invalid_titles(titles: list[str]) -> None:
    with TestClient(app) as client:
        response = client.get("/stats/compare", params={"titles": titles})

    assert response.status_code == 422


def test_compare_for_unknown_dataset_returns_404() -> None:
    with TestClient(app) as client:
        response = client.get(
            "/stats/compare",
            params={
                "dataset_id": str(uuid4()),
                "titles": ["Data Analyst", "ML Engineer"],
            },
        )

    assert response.status_code == 404
