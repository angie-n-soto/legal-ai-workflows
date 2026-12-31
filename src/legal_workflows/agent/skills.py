"""Read the four SKILL.md files. The model sees a short list and opens the one it needs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parents[3] / "skills"


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str


def load_skills(folder: Path = SKILLS_DIR) -> dict[str, Skill]:
    skills = {}
    for path in sorted(folder.glob("*/SKILL.md")):
        _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
        fields = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
        skills[fields["name"]] = Skill(fields["name"], fields["description"], body.strip())
    return skills
