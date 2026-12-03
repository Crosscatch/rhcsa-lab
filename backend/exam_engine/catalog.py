from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field

from backend.grading.checks import Params, REGISTRY
from backend.grading import observations
from backend.virtualization.model import ROOT

Points = Annotated[int, Field(gt=0)]


class UniqueLoader(yaml.SafeLoader):
    pass


def mapping(loader, node):
    result = {}
    for key, value in node.value:
        key = loader.construct_object(key)
        if key in result:
            raise ValueError(f"Duplicate YAML key: {key}")
        result[key] = loader.construct_object(value, deep=True)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


class Task(Params):
    id: str
    description: str
    points: Points
    check: str
    post_check: str | None = None
    parameters: dict
    persistent: bool = False
    dependencies: list[str] = []
    server: Literal["servera", "serverb"] | None = None


class Question(Params):
    id: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")]
    title: str
    description: str
    topic: str
    server: Literal["servera", "serverb"]
    points: Points
    hint: str
    reset_outputs: list[Annotated[str, Field(pattern=r"^/var/tmp/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")]] = []
    subtasks: list[Task]


class Exam(Params):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$")]
    title: str
    description: str
    difficulty: str
    duration_minutes: Points
    total_points: Points
    passing_threshold: Points
    setup: bool = False
    initial_environment: str
    questions: list[Question]


def read(path):
    return yaml.load(path.read_text(), Loader=UniqueLoader)


def load_exam(folder):
    data = read(folder / "exam.yaml")
    files = data["questions"]
    if any(Path(f).name != f or not f.endswith(".yaml") for f in files):
        raise ValueError("Invalid question filename")
    data["questions"] = [read(folder / "questions" / f) for f in files]
    exam = Exam.model_validate(data)
    if exam.id != folder.name or not exam.questions:
        raise ValueError("Exam identity or question list invalid")
    ids = set()
    done = set()
    for q in exam.questions:
        if q.id in ids or sum(t.points for t in q.subtasks) != q.points:
            raise ValueError(f"{q.id}: duplicate question or invalid points")
        ids.add(q.id)
        for t in q.subtasks:
            if t.id in ids or not t.id.startswith(q.id + ".") or t.check not in REGISTRY:
                raise ValueError(f"{t.id}: duplicate ID or unsupported check")
            if not set(t.dependencies) <= done:
                raise ValueError(f"{t.id}: dependency must precede its dependent check")
            REGISTRY[t.check][0].model_validate(t.parameters)
            if t.post_check:
                if not t.persistent or t.post_check not in REGISTRY:
                    raise ValueError(f"{t.id}: invalid post-reboot check")
                REGISTRY[t.post_check][0].model_validate(t.parameters)
            ids.add(t.id)
            done.add(t.id)
    if exam.total_points != sum(q.points for q in exam.questions) or exam.passing_threshold > exam.total_points:
        raise ValueError("Invalid exam total or threshold")
    return exam


def catalog():
    return {path.parent.name: load_exam(path.parent) for path in sorted((ROOT / "exams").glob("*/exam.yaml"))}
