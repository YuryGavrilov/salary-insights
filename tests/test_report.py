from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from salary_api.datasets import REQUIRED_COLUMNS
from salary_api.main import app


def test_report_download_matches_estimate() -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "salaries.csv"
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": (example.name, example.read_bytes(), "text/csv")},
        )
        assert upload.status_code == 201
        params = {
            "dataset_id": upload.json()["dataset_id"],
            "title": "Data Analyst",
            "year": 2025,
        }
        estimate = client.get("/estimate", params=params)
        report = client.get("/report", params=params)

    assert estimate.status_code == report.status_code == 200
    assert report.headers["content-type"] == "text/markdown; charset=utf-8"
    assert report.headers["content-disposition"] == 'attachment; filename="salary-report.md"'
    assert report.text.startswith("# Отчёт по зарплатам\n")
    assert f'| Датасет | {params["dataset_id"]} |' in report.text
    assert "| Должность | Data Analyst |" in report.text
    assert "| Год | 2025 |" in report.text
    assert "| Валюта | USD |" in report.text
    assert "| Период | Год |" in report.text

    values = estimate.json()
    assert f'| 25-й процентиль | {values["p25"]:.2f} |' in report.text
    assert f'| Медиана | {values["median"]:.2f} |' in report.text
    assert f'| 75-й процентиль | {values["p75"]:.2f} |' in report.text
    assert f'| Строк в расчёте | {values["rows_used"]} |' in report.text


def test_report_uses_profile_filters_and_title_rules() -> None:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        "BI Analyst,12000,2025,EN,100",
        "Business Intelligence Analyst,24000,2025,EN,100",
        "BI Analyst,36000,2025,EN,50",
        "Data Analyst,18000,2025,EN,100",
        "BI Analyst,48000,2025,MI,100",
        "Business Intelligence Analyst,72000,2024,EN,100",
    ]
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("sample.csv", "\n".join(rows).encode("utf-8"), "text/csv")},
        )
        assert upload.status_code == 201
        rule = client.post(
            "/title-rules",
            json={"source_title": "BI Analyst", "target_title": "Business Intelligence Analyst"},
        )
        assert rule.status_code == 201
        profile = client.post(
            "/profiles",
            json={
                "name": "Рубли | за месяц",
                "currency": "RUB",
                "exchange_rate": 100,
                "tax_rate": 0.1,
                "period": "month",
                "min_group_size": 2,
            },
        )
        assert profile.status_code == 201
        report = client.get(
            "/report",
            params={
                "dataset_id": upload.json()["dataset_id"],
                "profile_id": profile.json()["profile_id"],
                "title": "BI Analyst",
                "year": 2025,
                "experience_level": "en",
                "remote_ratio": 100,
            },
        )

    assert report.status_code == 200
    assert r"| Профиль | Рубли \| за месяц |" in report.text
    assert "| Уровень опыта | EN |" in report.text
    assert "| Удалённая работа | 100% |" in report.text
    assert "| Валюта | RUB |" in report.text
    assert "| Период | Месяц |" in report.text
    assert "| 25-й процентиль | 112500.00 |" in report.text
    assert "| Медиана | 135000.00 |" in report.text
    assert "| 75-й процентиль | 157500.00 |" in report.text
    assert "| Строк в расчёте | 2 |" in report.text


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"dataset_id": "00000000-0000-0000-0000-000000000000"}, 404),
        ({"profile_id": "unknown"}, 404),
        ({"remote_ratio": 101}, 422),
        ({"title": "Несуществующая должность"}, 422),
    ],
)
def test_report_errors_are_returned_before_a_download(
    params: dict[str, str | int], status: int,
) -> None:
    with TestClient(app) as client:
        report = client.get("/report", params=params)

    assert report.status_code == status
    assert "content-disposition" not in report.headers
    assert report.json()["detail"]
