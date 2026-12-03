from __future__ import annotations

from dataclasses import dataclass


DEFAULT_SUBJECT = "law"


@dataclass(frozen=True)
class SubjectSpec:
    key: str
    label_zh: str
    label_en: str
    description_zh: str
    description_en: str


SUBJECT_SPECS: dict[str, SubjectSpec] = {
    "law": SubjectSpec(
        key="law",
        label_zh="法学AI辩体",
        label_en="Legal AI Debate",
        description_zh="面向法学生的法学辩论赛智能辩论体",
        description_en="AI debate partner for law students",
    ),
}


def normalize_subject(subject: str | None) -> str:
    value = (subject or "").strip().lower()
    return value if value in SUBJECT_SPECS else DEFAULT_SUBJECT


def get_subject_spec(subject: str | None) -> SubjectSpec:
    return SUBJECT_SPECS[normalize_subject(subject)]


def list_subject_specs() -> list[SubjectSpec]:
    return list(SUBJECT_SPECS.values())


def subject_label(subject: str | None, language: str = "zh") -> str:
    spec = get_subject_spec(subject)
    return spec.label_en if language == "en" else spec.label_zh


def subject_description(subject: str | None, language: str = "zh") -> str:
    spec = get_subject_spec(subject)
    return spec.description_en if language == "en" else spec.description_zh
