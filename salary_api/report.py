from collections.abc import Iterator, Mapping
from html import escape

from salary_api.stats import SalaryEstimate


def iter_salary_report(details: Mapping[str, str], estimate: SalaryEstimate) -> Iterator[str]:
    """По очереди отдать строки Markdown для скачивания отчёта."""
    yield "# Отчёт по зарплатам\n\n"
    yield "| Параметр | Значение |\n"
    yield "| --- | --- |\n"
    for label, value in details.items():
        cell = escape(" ".join(value.splitlines()), quote=False)
        cell = cell.replace("\\", "\\\\").replace("|", r"\|")
        yield f"| {label} | {cell} |\n"

    yield "\n| Показатель | Значение |\n"
    yield "| --- | ---: |\n"
    yield f"| 25-й процентиль | {estimate.p25:.2f} |\n"
    yield f"| Медиана | {estimate.median:.2f} |\n"
    yield f"| 75-й процентиль | {estimate.p75:.2f} |\n"
    yield f"| Строк в расчёте | {estimate.rows_used} |\n"
