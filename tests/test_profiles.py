from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from salary_api import profiles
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
