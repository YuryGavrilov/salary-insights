from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Запускать тесты с отдельным каталогом для локальных JSON-файлов."""
    monkeypatch.chdir(tmp_path)
