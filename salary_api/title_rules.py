from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter

from salary_api.settings_store import JsonStore, SettingsError

JobTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
router = APIRouter(prefix="/title-rules", tags=["Правила должностей"])


class TitleRuleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_title: JobTitle
    target_title: JobTitle


class TitleRule(TitleRuleSettings):
    rule_id: str


class TitleRuleNotFoundError(SettingsError):
    status_code = 404


class TitleRuleConflictError(SettingsError):
    status_code = 409


store = JsonStore(
    Path(".salary-insights") / "title-rules.json",
    TypeAdapter(dict[str, TitleRule]),
    "правил объединения должностей",
)


def normalize_title(title: str) -> str:
    return title.strip().casefold()


def resolve_title(title: str, aliases: Mapping[str, str]) -> str:
    key = normalize_title(title)
    return aliases.get(key, key)


def build_title_aliases(rules: Iterable[TitleRule]) -> dict[str, str]:
    """Проверить правила и сопоставить каждому варианту итоговое название."""
    targets: dict[str, str] = {}
    for rule in rules:
        source = normalize_title(rule.source_title)
        if source in targets:
            raise TitleRuleConflictError(
                f"Для «{rule.source_title}» уже задано правило объединения."
            )
        targets[source] = normalize_title(rule.target_title)

    aliases: dict[str, str] = {}
    for source in targets:
        visited: set[str] = set()
        current = source
        while current in targets and current not in aliases:
            if current in visited:
                raise TitleRuleConflictError("Правила образуют замкнутую цепочку.")
            visited.add(current)
            current = targets[current]

        final_title = aliases.get(current, current)
        for title in visited:
            aliases[title] = final_title
    return aliases


def get_title_aliases() -> dict[str, str]:
    return build_title_aliases(store.read().values())


def require_rule(rules: dict[str, TitleRule], rule_id: str) -> TitleRule:
    rule = rules.get(rule_id)
    if rule is None:
        raise TitleRuleNotFoundError("Правило с таким ID не найдено.")
    return rule


@router.get("", summary="Показать список правил")
def list_title_rules() -> list[TitleRule]:
    return list(store.read().values())


@router.get("/{rule_id}", summary="Показать правило")
def get_title_rule(rule_id: str) -> TitleRule:
    return require_rule(store.read(), rule_id)


@router.post("", status_code=201, summary="Создать правило")
def create_title_rule(settings: TitleRuleSettings) -> TitleRule:
    rule = TitleRule(rule_id=str(uuid4()), **settings.model_dump())
    with store.edit() as rules:
        rules[rule.rule_id] = rule
        build_title_aliases(rules.values())
    return rule


@router.put("/{rule_id}", summary="Обновить правило")
def update_title_rule(rule_id: str, settings: TitleRuleSettings) -> TitleRule:
    rule = TitleRule(rule_id=rule_id, **settings.model_dump())
    with store.edit() as rules:
        require_rule(rules, rule_id)
        rules[rule_id] = rule
        build_title_aliases(rules.values())
    return rule


@router.delete("/{rule_id}", status_code=204, summary="Удалить правило")
def delete_title_rule(rule_id: str) -> Response:
    with store.edit() as rules:
        require_rule(rules, rule_id)
        del rules[rule_id]
    return Response(status_code=204)
