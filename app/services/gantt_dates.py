"""Диапазоны дат для диаграммы Ганта (Frappe Gantt: end — эксклюзивный)."""
from datetime import date, timedelta
from typing import TYPE_CHECKING, Tuple

if TYPE_CHECKING:
    from ..models import Project, Task


def compute_task_bar_range(task: "Task", project: "Project") -> Tuple[date, date]:
    """Вернуть (start_inclusive, end_inclusive)."""
    today = date.today()
    sp = task.story_points
    days = max(1, min(int(sp), 730)) if sp is not None else 1

    if task.start_date and task.due_date:
        if task.due_date < task.start_date:
            return task.start_date, task.start_date + timedelta(days=1)
        return task.start_date, task.due_date

    if task.due_date:
        start = task.due_date - timedelta(days=days - 1)
        return start, task.due_date

    if task.start_date:
        return task.start_date, task.start_date + timedelta(days=days - 1)

    pstart = project.start_date or today
    return pstart, pstart + timedelta(days=days - 1)


def frappe_end_exclusive(end_inclusive: date) -> date:
    return end_inclusive + timedelta(days=1)


def inclusive_end_from_frappe(exclusive_end: date) -> date:
    return exclusive_end - timedelta(days=1)
