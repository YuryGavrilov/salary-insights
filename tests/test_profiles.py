from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from salary_api import profiles
from salary_api.datasets import REQUIRED_COLUMNS
from salary_api.main import app
from salary_api.profiles import Profile, ProfileStore


@pytest.fixture
def profile_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "profiles.json"
    monkeypatch.setattr(profiles, "store", ProfileStore(path))
    return path


def test_profiles_are_saved_through_create_update_and_delete(profile_file: Path) -> None:
    settings = {
        "name": "В рублях за месяц",
        "currency": "RUB",
        "exchange_rate": 95.0,
        "tax_rate": 0.13,
        "period": "month",
        "outlier_k": 1.5,
        "min_group_size": 30,
    }
    with TestClient(app) as client:
        created = client.post("/profiles", json=settings)
        assert created.status_code == 201
        profile_id = str(UUID(created.json()["profile_id"]))
        assert created.json() == {"profile_id": profile_id, **settings}
        assert ProfileStore(profile_file).read()[profile_id].currency == "RUB"

        response = client.get("/profiles")
        assert response.status_code == 200
        assert {item["profile_id"] for item in response.json()} == {"default", profile_id}
        profile_url = f"/profiles/{profile_id}"
        assert client.get(profile_url).json() == created.json()

        updated = client.put(profile_url, json={**settings, "exchange_rate": 100.0})
        assert updated.status_code == 200
        assert updated.json()["profile_id"] == profile_id
        assert ProfileStore(profile_file).read()[profile_id].exchange_rate == 100.0

        deleted = client.delete(profile_url)
        assert deleted.status_code == 204
        assert deleted.content == b""
        assert client.get(profile_url).status_code == 404
        assert set(ProfileStore(profile_file).read()) == {"default"}


def test_default_profile_is_available_and_protected(profile_file: Path) -> None:
    with TestClient(app) as client:
        default = client.get("/profiles/default")
        assert default.status_code == 200
        assert default.json() == {
            "profile_id": "default",
            "name": "По умолчанию",
            "currency": "USD",
            "exchange_rate": 1.0,
            "tax_rate": 0.0,
            "period": "year",
            "outlier_k": None,
            "min_group_size": 1,
        }
        response = client.delete("/profiles/default")
        assert response.status_code == 409
        assert client.get("/profiles/default").json() == default.json()

    assert not profile_file.exists()


@pytest.mark.parametrize(
    "invalid_settings",
    [
        {"name": " "},
        {"exchange_rate": 0},
        {"tax_rate": 1.01},
        {"min_group_size": 0},
    ],
)
def test_profile_validation_preserves_storage(
    profile_file: Path, invalid_settings: dict[str, str | int | float]
) -> None:
    with TestClient(app) as client:
        response = client.post("/profiles", json={"name": "Тест", **invalid_settings})

    assert response.status_code == 422
    assert not profile_file.exists()


def test_profile_edit_leaves_previous_file_when_operation_fails(
    profile_file: Path,
) -> None:
    store = ProfileStore(profile_file)
    with store.edit() as entries:
        entries["saved"] = Profile(profile_id="saved", name="Сохранённый")
    previous = profile_file.read_bytes()

    with pytest.raises(RuntimeError, match="Ошибка при изменении"):
        with store.edit() as entries:
            del entries["saved"]
            raise RuntimeError("Ошибка при изменении")

    assert profile_file.read_bytes() == previous
    assert "saved" in store.read()


def test_corrupt_profile_file_returns_error_and_keeps_bytes(profile_file: Path) -> None:
    original = b"{broken json"
    profile_file.write_bytes(original)
    with TestClient(app) as client:
        response = client.post("/profiles", json={"name": "Новый"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Не удалось прочитать файл профилей."}
    assert profile_file.read_bytes() == original


def upload_profile_sample(client: TestClient) -> str:
    rows = [
        ",".join(REQUIRED_COLUMNS),
        "Data Analyst,12000,2025,EN,100",
        "Data Analyst,24000,2025,EN,100",
        "Data Analyst,36000,2025,EN,100",
        "Data Analyst,48000,2025,EN,100",
        "Data Analyst,240000,2025,EN,100",
        "Machine Learning Engineer,60000,2025,EN,100",
        "Machine Learning Engineer,120000,2025,EN,100",
    ]
    response = client.post(
        "/datasets",
        files={"file": ("sample.csv", "\n".join(rows).encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 201
    return str(response.json()["dataset_id"])


def test_saved_profile_applies_to_all_statistics(profile_file: Path) -> None:
    with TestClient(app) as client:
        dataset_id = upload_profile_sample(client)
        profile = client.post(
            "/profiles",
            json={
                "name": "Рубли в месяц",
                "currency": "RUB",
                "exchange_rate": 100,
                "tax_rate": 0.1,
                "period": "month",
                "outlier_k": 1.5,
                "min_group_size": 2,
            },
        )
        assert profile.status_code == 201
        params = {
            "dataset_id": dataset_id,
            "profile_id": profile.json()["profile_id"],
            "year": 2025,
        }
        single_title = {**params, "title": "Data Analyst"}
        median = client.get("/stats/median", params=single_title)
        estimate = client.get("/estimate", params=single_title)
        comparison = client.get(
            "/stats/compare",
            params={**params, "titles": ["Data Analyst", "Machine Learning Engineer"]},
        )

    units = {"currency": "RUB", "period": "month"}
    assert median.status_code == estimate.status_code == comparison.status_code == 200
    assert median.json() == {"median_salary": 225_000.0, "rows_used": 4, **units}
    assert estimate.json() == {
        "p25": 157_500.0,
        "median": 225_000.0,
        "p75": 292_500.0,
        "rows_used": 4,
        **units,
    }
    assert comparison.json() == [
        {"title": "Data Analyst", "median_salary": 225_000.0, "rows_used": 4, **units},
        {
            "title": "Machine Learning Engineer",
            "median_salary": 675_000.0,
            "rows_used": 2,
            **units,
        },
    ]


def test_profile_checks_minimum_after_removing_outliers(profile_file: Path) -> None:
    with TestClient(app) as client:
        dataset_id = upload_profile_sample(client)
        profile = client.post(
            "/profiles",
            json={"name": "Минимум пять", "outlier_k": 1.5, "min_group_size": 5},
        )
        assert profile.status_code == 201
        response = client.get(
            "/estimate",
            params={
                "dataset_id": dataset_id,
                "profile_id": profile.json()["profile_id"],
                "title": "Data Analyst",
            },
        )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Минимум записей для профиля 5, после фильтрации осталось 4."
    }


def test_statistics_with_unknown_profile_returns_404(profile_file: Path) -> None:
    with TestClient(app) as client:
        response = client.get("/stats/median", params={"profile_id": "missing"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Профиль с таким ID не найден."}


def test_profile_rejects_salary_overflow(profile_file: Path) -> None:
    with TestClient(app) as client:
        dataset_id = upload_profile_sample(client)
        profile = client.post(
            "/profiles", json={"name": "Большой курс", "exchange_rate": 1e308}
        )
        assert profile.status_code == 201
        response = client.get(
            "/estimate",
            params={"dataset_id": dataset_id, "profile_id": profile.json()["profile_id"]},
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "Курс профиля даёт слишком большую сумму для расчёта."}
