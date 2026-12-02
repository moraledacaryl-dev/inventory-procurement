from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, Field, ConfigDict, model_validator
from typing import Literal

MaterialKind = Literal['unspecified','purchased','semi_finished','menu','non_stocked','packaging','utility']


class AllergenDeclaration(BaseModel):
    contains: list[str]=Field(default_factory=list,max_length=30)
    may_contain: list[str]=Field(default_factory=list,max_length=30)
    verified: bool
    supplier_or_batch_evidence: str=Field(min_length=5,max_length=1000)


ZERO = Decimal("0")


class ORMModel(BaseModel): model_config = ConfigDict(from_attributes=True)


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    parent_id: str | None = None
    sort_order: int = 0


class CategoryOut(ORMModel):
    id: str
    name: str
    description: str | None
    parent_id: str | None = None
    sort_order: int = 0
    is_active: bool


class UnitCreate(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    precision: int = Field(default=3, ge=0, le=6)


class UnitOut(ORMModel):
    id: str
    code: str
    name: str
    precision: int
    is_active: bool


class LocationCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    location_type: str = "storeroom"
    parent_id: str | None = None


class LocationOut(ORMModel):
    id: str
    code: str
    name: str
    location_type: str
    parent_id: str | None
    is_active: bool


class ItemCreate(BaseModel):
    allergen_declaration: AllergenDeclaration | None = None
    material_kind: MaterialKind = 'unspecified'
    sku: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=180)
    description: str | None = None
    category_id: str
    base_unit_id: str
    record_class_id: str | None = None
    item_type_id: str | None = None
    primary_workspace_id: str | None = None
    department_id: str | None = None
    cost_center_id: str | None = None
    default_location_id: str | None = None
    track_stock: bool = True
    allow_negative_stock: bool = False
    minimum_stock: Decimal = Field(default=ZERO, ge=0)
    standard_cost: Decimal = Field(default=ZERO, ge=0)

    @model_validator(mode='after')
    def reference_stock_default(self):
        if self.material_kind in {'menu','non_stocked'} and 'track_stock' not in self.model_fields_set:
            self.track_stock=False
        return self


class ItemUpdate(BaseModel):
    allergen_declaration: AllergenDeclaration | None = None
    material_kind: MaterialKind | None = None
    name: str | None = Field(default=None, min_length=1, max_length=180)
    description: str | None = None
    category_id: str | None = None
    base_unit_id: str | None = None
    record_class_id: str | None = None
    item_type_id: str | None = None
    primary_workspace_id: str | None = None
    department_id: str | None = None
    cost_center_id: str | None = None
    default_location_id: str | None = None
    track_stock: bool | None = None
    allow_negative_stock: bool | None = None
    minimum_stock: Decimal | None = Field(default=None, ge=0)
    standard_cost: Decimal | None = Field(default=None, ge=0)
    is_active: bool | None = None


class ItemOut(ORMModel):
    allergen_declaration: AllergenDeclaration | None = None
    material_kind: str = 'unspecified'
    id: str
    sku: str
    name: str
    description: str | None
    category_id: str
    base_unit_id: str
    record_class_id: str | None = None
    item_type_id: str | None = None
    primary_workspace_id: str | None = None
    department_id: str | None = None
    cost_center_id: str | None = None
    default_location_id: str | None = None
    track_stock: bool
    allow_negative_stock: bool
    minimum_stock: Decimal
    standard_cost: Decimal
    is_active: bool


class ItemBalanceDetail(BaseModel):
    location_id: str; location_code: str; location_name: str; quantity: Decimal; average_cost: Decimal; inventory_value: Decimal; updated_at: datetime | None


class ItemMovementDetail(BaseModel):
    id: str; location_id: str; location_name: str; document_number: str; document_type: str; quantity: Decimal; unit_cost: Decimal; reason: str | None; created_at: datetime


class ItemDetail(BaseModel):
    item: ItemOut
    category: CategoryOut
    base_unit: UnitOut
    totals: dict[str, Decimal | int]
    balances: list[ItemBalanceDetail]
    recent_movements: list[ItemMovementDetail]


class StockLineIn(BaseModel):
    item_id: str; quantity: Decimal = Field(gt=0); unit_cost: Decimal = Field(default=ZERO, ge=0); reason: str | None = None


class ReceiptCreate(BaseModel):
    location_id: str; lines: list[StockLineIn] = Field(min_length=1); reference: str | None = None; notes: str | None = None; idempotency_key: str | None = None


class IssueCreate(ReceiptCreate): pass


class TransferCreate(BaseModel):
    source_location_id: str; destination_location_id: str; lines: list[StockLineIn] = Field(min_length=1); reference: str | None = None; notes: str | None = None; idempotency_key: str | None = None


class AdjustmentLineIn(BaseModel):
    item_id: str; quantity_delta: Decimal; unit_cost: Decimal = Field(default=ZERO, ge=0); reason: str = Field(min_length=1)


class AdjustmentCreate(BaseModel):
    location_id: str; lines: list[AdjustmentLineIn] = Field(min_length=1); reference: str | None = None; notes: str | None = None; idempotency_key: str | None = None


class MovementOut(ORMModel):
    id: str; line_number: int; item_id: str; location_id: str; quantity: Decimal; unit_cost: Decimal; reason: str | None; created_at: datetime


class DocumentOut(ORMModel):
    id: str; document_number: str; document_type: str; status: str; reference: str | None; notes: str | None; posted_at: datetime; movements: list[MovementOut]


class BalanceOut(ORMModel):
    item_id: str; location_id: str; quantity: Decimal; average_cost: Decimal; updated_at: datetime


class CountCreate(BaseModel):
    location_id: str; notes: str | None = None; blind_count: bool = True; approval_threshold: Decimal = Field(default=ZERO, ge=0)


class CountEntry(BaseModel):
    item_id: str; counted_quantity: Decimal = Field(ge=0); note: str | None = None


class CountSubmit(BaseModel): lines: list[CountEntry] = Field(min_length=1)


class CountLineOut(ORMModel):
    id: str; item_id: str; system_quantity: Decimal | None; counted_quantity: Decimal | None; note: str | None


class CountOut(ORMModel):
    id: str; count_number: str; location_id: str; status: str; notes: str | None; blind_count: bool; approval_threshold: Decimal; approved_by_user_id: str | None; approved_at: datetime | None; created_at: datetime; posted_document_id: str | None; lines: list[CountLineOut]


class CountWorksheetLine(BaseModel): item_id: str; counted_quantity: Decimal | None; note: str | None
class CountWorksheet(BaseModel): id: str; count_number: str; location_id: str; blind_count: bool; lines: list[CountWorksheetLine]
