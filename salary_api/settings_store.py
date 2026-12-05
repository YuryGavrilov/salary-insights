from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from pydantic import TypeAdapter, ValidationError


class SettingsError(RuntimeError):
    """Ошибка работы с сохранёнными настройками."""

    status_code = 500


class JsonStore[Entry]:
    def __init__(
        self,
        path: Path,
        adapter: TypeAdapter[dict[str, Entry]],
        label: str,
        error_type: type[SettingsError] = SettingsError,
    ) -> None:
        self._path = path
        self._adapter = adapter
        self._label = label
        self._error_type = error_type
        self._lock = Lock()

    def read(self) -> dict[str, Entry]:
        with self._lock:
            return self._load()

    @contextmanager
    def edit(self) -> Iterator[dict[str, Entry]]:
        """Удержать блокировку до записи и сохранить только успешное изменение."""
        with self._lock:
            entries = self._load()
            yield entries
            self._save(entries)

    def _load(self) -> dict[str, Entry]:
        try:
            return self._adapter.validate_json(self._path.read_bytes())
        except FileNotFoundError:
            return {}
        except (OSError, ValidationError) as error:
            raise self._error_type(f"Не удалось прочитать файл {self._label}.") from error

    def _save(self, entries: dict[str, Entry]) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=self._path.parent) as temp_folder:
                temp_file = Path(temp_folder) / self._path.name
                temp_file.write_bytes(self._adapter.dump_json(entries, indent=2) + b"\n")
                temp_file.replace(self._path)
        except OSError as error:
            raise self._error_type(f"Не удалось сохранить файл {self._label}.") from error
