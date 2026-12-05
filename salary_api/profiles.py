from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)

DEFAULT_PROFILE_ID = "default"
router = APIRouter(prefix="/profiles", tags=["Профили"])


class ProfileSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    exchange_rate: float = Field(default=1.0, gt=0, allow_inf_nan=False)
    tax_rate: float = Field(default=0.0, ge=0, le=1)
    period: Literal["year", "month"] = "year"
    outlier_k: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    min_group_size: int = Field(default=1, ge=1)


class Profile(ProfileSettings):
    profile_id: str


class ProfileError(RuntimeError):
    """Ошибка работы с профилями."""

    status_code = 500


class ProfileNotFoundError(ProfileError):
    status_code = 404


class ProtectedProfileError(ProfileError):
    status_code = 409


class ProfileCalculationError(ProfileError):
    status_code = 422


PROFILE_JSON = TypeAdapter(dict[str, Profile])


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()

    def read(self) -> dict[str, Profile]:
        with self._lock:
            return self._load()

    @contextmanager
    def edit(self) -> Iterator[dict[str, Profile]]:
        """Заблокировать чтение и запись до завершения изменения профилей."""
        with self._lock:
            profiles = self._load()
            yield profiles
            self._save(profiles)

    def _load(self) -> dict[str, Profile]:
        try:
            profiles = PROFILE_JSON.validate_json(self._path.read_bytes())
        except FileNotFoundError:
            profiles = {}
        except (OSError, ValidationError) as error:
            raise ProfileError("Не удалось прочитать файл профилей.") from error

        profiles.setdefault(
            DEFAULT_PROFILE_ID,
            Profile(profile_id=DEFAULT_PROFILE_ID, name="По умолчанию"),
        )
        return profiles

    def _save(self, profiles: dict[str, Profile]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=self._path.parent) as temp_folder:
                temp_file = Path(temp_folder) / self._path.name
                temp_file.write_bytes(PROFILE_JSON.dump_json(profiles, indent=2) + b"\n")
                temp_file.replace(self._path)
        except OSError as error:
            raise ProfileError("Не удалось сохранить файл профилей.") from error


store = ProfileStore(Path(".salary-insights") / "profiles.json")


def require_profile(profiles: dict[str, Profile], profile_id: str) -> Profile:
    profile = profiles.get(profile_id)
    if profile is None:
        raise ProfileNotFoundError("Профиль с таким ID не найден.")
    return profile


@router.get("", summary="Показать список профилей")
def list_profiles() -> list[Profile]:
    return list(store.read().values())


@router.get("/{profile_id}", summary="Показать профиль")
def get_profile(profile_id: str) -> Profile:
    return require_profile(store.read(), profile_id)


@router.post("", status_code=201, summary="Создать профиль")
def create_profile(settings: ProfileSettings) -> Profile:
    profile = Profile(profile_id=str(uuid4()), **settings.model_dump())
    with store.edit() as profiles:
        profiles[profile.profile_id] = profile
    return profile


@router.put("/{profile_id}", summary="Обновить профиль")
def update_profile(profile_id: str, settings: ProfileSettings) -> Profile:
    profile = Profile(profile_id=profile_id, **settings.model_dump())
    with store.edit() as profiles:
        require_profile(profiles, profile_id)
        profiles[profile_id] = profile
    return profile


@router.delete("/{profile_id}", status_code=204, summary="Удалить профиль")
def delete_profile(profile_id: str) -> Response:
    if profile_id == DEFAULT_PROFILE_ID:
        raise ProtectedProfileError("Профиль по умолчанию защищён от удаления.")

    with store.edit() as profiles:
        require_profile(profiles, profile_id)
        del profiles[profile_id]

    return Response(status_code=204)
