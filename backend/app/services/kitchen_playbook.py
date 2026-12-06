import base64
import binascii
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1800)]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9-]{1,11}$")]
Section = tuple[Text, Annotated[list[Text], Field(min_length=1, max_length=30)]]
Group = tuple[Text, Annotated[list[tuple[Text, Text]], Field(min_length=1, max_length=45)]]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ReferencePage(Strict):
    page: int = Field(ge=1, le=10000)
    jpeg: str = Field(max_length=450000)


class CookCard(Strict):
    code: Code
    name: Text
    station: Text
    label: Text
    intro: Text
    ingredients: list[Group] = Field(max_length=18)
    portion_bases: list[Annotated[int, Field(ge=1, le=120)] | None] | None = Field(default=None, max_length=18)
    setup: list[Section] = Field(max_length=15)
    method: list[Section] = Field(min_length=1, max_length=18)
    note: Text
    flow: list[Text] = Field(max_length=6)
    related: Code | None = None
    visual: Literal["proof", "waterbath", "lava", "split"] | None = None
    pages: list[int] = Field(max_length=14)

    @model_validator(mode="after")
    def portion_bases_match_groups(self):
        if self.portion_bases is not None and len(self.portion_bases) != len(self.ingredients):
            raise ValueError("Portion bases must align with ingredient groups.")
        return self


class PlaybookEdition(Strict):
    schema_version: Literal[1]
    edition: str = Field(min_length=1, max_length=60)
    cards: list[CookCard] = Field(min_length=1, max_length=150)
    references: list[ReferencePage] = Field(max_length=220)

    @model_validator(mode="after")
    def links_are_complete(self):
        codes = {row.code for row in self.cards}
        pages = {ref.page for ref in self.references}
        if len(codes) != len(self.cards) or len(pages) != len(self.references):
            raise ValueError("Recipe codes and reference page numbers must be unique.")
        if any((row.related and row.related not in codes) or not set(row.pages) <= pages for row in self.cards):
            raise ValueError("A card points to a missing recipe or reference page.")
        for ref in self.references:
            try:
                data = base64.b64decode(ref.jpeg, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("A reference image is not valid base64.") from exc
            if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
                raise ValueError("Only JPEG reference images are allowed.")
        return self


def playbook_rows(edition):
    return [card_summary(row, edition.edition) for row in edition.payload["cards"]]


def card_summary(row, edition):
    return {
        "key": "playbook:" + row["code"], "code": row["code"], "name": row["name"],
        "version": edition, "kind": "playbook", "status": "playbook_reference",
        "source_status": row["label"], "station": row["station"],
        "formulation_role": "kitchen_playbook",
    }


def playbook_card(row, edition, refs):
    images = []
    for page in row["pages"]:
        jpeg = refs[page]
        images.append({
            "label": f"R15.1 · source page {page}", "sha256": hashlib.sha256(jpeg.encode()).hexdigest(),
            "text": "", "image": "data:image/jpeg;base64," + jpeg,
        })
    view = {k: row[k] for k in ("intro", "ingredients", "setup", "method", "note", "flow", "related", "visual")}
    if row.get("portion_bases") is not None:
        view["portion_bases"] = row["portion_bases"]
    return {
        **card_summary(row, edition), "cook_view": view, "source": "Private kitchen playbook",
        "notes": row["note"], "release_blockers": [], "source_evidence": images,
        "ingredients": [], "yield": {"quantity": None, "unit": None, "source": row["intro"], "verified": False},
        "allergen_note": "Check actual supplier labels and all batch ingredients before service.",
        "guidance": "Reading reference only. A status label is not production or stock approval.",
    }


def payload_sha(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
