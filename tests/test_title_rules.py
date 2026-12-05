import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from salary_api.datasets import REQUIRED_COLUMNS
from salary_api.main import app

RULES_FILE = Path(".salary-insights") / "title-rules.json"
BI_RULE = {
    "source_title": "BI Analyst",
    "target_title": "Business Intelligence Analyst",
}


def test_title_rule_crud_persists_changes() -> None:
    with TestClient(app) as client:
        assert client.get("/title-rules").json() == []
        assert not RULES_FILE.exists()

        created = client.post(
            "/title-rules", json={**BI_RULE, "source_title": " BI Analyst "}
        )
        assert created.status_code == 201
        rule_id = created.json()["rule_id"]
        rule = {"rule_id": rule_id, **BI_RULE}
        url = f"/title-rules/{rule_id}"
        assert created.json() == rule
        assert client.get("/title-rules").json() == [rule]
        assert client.get(url).json() == rule
        assert json.loads(RULES_FILE.read_bytes()) == {rule_id: rule}

        updated_settings = {**BI_RULE, "target_title": "BI Specialist"}
        updated = client.put(url, json=updated_settings)
        assert updated.status_code == 200
        assert updated.json() == {"rule_id": rule_id, **updated_settings}
        assert json.loads(RULES_FILE.read_bytes()) == {rule_id: updated.json()}

        deleted = client.delete(url)
        assert deleted.status_code == 204
        assert deleted.content == b""
        assert client.get(url).status_code == 404
        assert client.put(url, json=BI_RULE).status_code == 404
        assert client.delete(url).status_code == 404
        assert json.loads(RULES_FILE.read_bytes()) == {}


@pytest.mark.parametrize(
    "conflict",
    [
        {"source_title": " bi analyst ", "target_title": "Data Analyst"},
        {"source_title": "Business Intelligence Analyst", "target_title": "BI Analyst"},
        {"source_title": "Data Analyst", "target_title": "data analyst"},
    ],
)
def test_title_rule_conflicts_keep_previous_file(conflict: dict[str, str]) -> None:
    with TestClient(app) as client:
        created = client.post("/title-rules", json=BI_RULE)
        assert created.status_code == 201
        previous = RULES_FILE.read_bytes()

        response = client.post("/title-rules", json=conflict)

    assert response.status_code == 409
    assert RULES_FILE.read_bytes() == previous


def test_title_rule_update_rejects_cycle() -> None:
    with TestClient(app) as client:
        assert client.post("/title-rules", json=BI_RULE).status_code == 201
        settings = {
            "source_title": "Business Intelligence Analyst",
            "target_title": "BI Specialist",
        }
        created = client.post("/title-rules", json=settings)
        assert created.status_code == 201
        url = f"/title-rules/{created.json()['rule_id']}"
        previous = RULES_FILE.read_bytes()

        response = client.put(url, json={**settings, "target_title": "BI Analyst"})
        assert response.status_code == 409
        assert client.get(url).json() == created.json()

    assert RULES_FILE.read_bytes() == previous


def test_title_rule_requires_nonempty_titles() -> None:
    with TestClient(app) as client:
        response = client.post("/title-rules", json={**BI_RULE, "target_title": " "})

    assert response.status_code == 422
    assert not RULES_FILE.exists()


def test_title_rules_group_rows_for_statistics() -> None:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        " BI Analyst ,100,2025,EN,100",
        "Business Intelligence Analyst,300,2025,EN,100",
        "Data Analyst,500,2025,EN,100",
        "BI Analyst,900,2024,EN,100",
        "Senior BI Analyst,700,2025,EN,100",
    ]
    with TestClient(app) as client:
        upload = client.post(
            "/datasets",
            files={"file": ("sample.csv", "\n".join(rows).encode("utf-8"), "text/csv")},
        )
        assert upload.status_code == 201
        filters = {"dataset_id": upload.json()["dataset_id"], "year": 2025}
        assert client.post("/title-rules", json=BI_RULE).status_code == 201
        chain = {
            "source_title": "Business Intelligence Analyst",
            "target_title": "BI Specialist",
        }
        created = client.post("/title-rules", json=chain)
        assert created.status_code == 201

        median = client.get("/stats/median", params={**filters, "title": "BI Specialist"})
        assert median.status_code == 200
        assert median.json() == {"median_salary_usd": 200.0, "rows_used": 2}

        estimate = client.get("/estimate", params={**filters, "title": "bi analyst"})
        assert estimate.status_code == 200
        assert estimate.json() == {"p25": 150.0, "median": 200.0, "p75": 250.0, "rows_used": 2}

        comparison = client.get(
            "/stats/compare",
            params={**filters, "titles": ["BI Analyst", "Data Analyst"]},
        )
        assert comparison.status_code == 200
        assert comparison.json() == [
            {"title": "BI Analyst", "median_salary_usd": 200.0, "rows_used": 2},
            {"title": "Data Analyst", "median_salary_usd": 500.0, "rows_used": 1},
        ]
        assert client.get(
            "/stats/compare",
            params={**filters, "titles": ["BI Analyst", "BI Specialist"]},
        ).status_code == 422

        rule_id = created.json()["rule_id"]
        assert client.delete(f"/title-rules/{rule_id}").status_code == 204
        assert client.get(
            "/stats/median", params={**filters, "title": "BI Specialist"}
        ).status_code == 422
