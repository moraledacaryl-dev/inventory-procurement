"""Count-only conversion from observed packaging, never from expected stock."""
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.count_packages import CountPackageProfile
from app.models.inventory import UnitOfMeasure
from app.services.count_entry import METRIC, checked_quantity

Grams = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
PositiveQuantity = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=4)]
Density = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=6)]


class PackageProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_label: str = Field(min_length=1, max_length=80)
    full_gross_g: PositiveQuantity | None = None
    label_net_quantity: PositiveQuantity | None = None
    label_net_unit: Literal["g", "ml"] | None = None
    label_net_weight_g: PositiveQuantity | None = None
    empty_tare_g: PositiveQuantity | None = None
    density_g_per_ml: Density | None = None
    density_confirmed: bool = False

    @model_validator(mode="after")
    def validate_evidence(self):
        self.package_label = " ".join(self.package_label.split())
        if not self.package_label or not self.package_label.isprintable():
            raise ValueError("Enter a matching brand and package label")
        if (self.label_net_quantity is None) != (self.label_net_unit is None):
            raise ValueError("Provide both the printed net amount and its unit")
        if self.label_net_weight_g is not None and self.label_net_unit != "ml":
            raise ValueError("Extra printed grams apply to a label with net mL")
        if self.density_confirmed and self.density_g_per_ml is None:
            raise ValueError("Enter a verified density before confirming it")
        if self.label_net_weight_g is not None and self.density_g_per_ml is not None:
            raise ValueError("Use either printed grams or measured product density, not both")
        if self.full_gross_g is not None and self.label_net_quantity is None:
            raise ValueError("A full gross weight must have a matching printed net amount")
        if self.full_gross_g is None and self.empty_tare_g is None:
            raise ValueError("Weigh an empty matching container or use a matching full package and its label")
        weight = label_weight_g(self)
        if self.full_gross_g is not None:
            if weight is None and self.empty_tare_g is None:
                raise ValueError("An mL-only label needs verified product density or an empty matching container")
            if weight is not None and self.full_gross_g <= weight:
                raise ValueError("Full gross weight must be greater than printed product weight")
            if self.empty_tare_g is not None and self.full_gross_g <= self.empty_tare_g:
                raise ValueError("Full gross weight must exceed empty container weight")
        return self


class PackageMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str = Field(min_length=1, max_length=36)
    gross_g: Grams


class SealedPackageCount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str = Field(min_length=1, max_length=36)
    quantity: int = Field(ge=0, le=1000000, strict=True)


class PackageInputs(BaseModel):
    package_measurements: list[PackageMeasurement] | None = Field(default=None, max_length=30)
    sealed_packages: list[SealedPackageCount] | None = Field(default=None, max_length=30)
    direct_quantity: Decimal | None = Field(default=None, ge=0)

    @property
    def has_package_counts(self) -> bool:
        return bool(self.package_measurements or self.sealed_packages)


class PackagePreview(PackageInputs):
    model_config = ConfigDict(extra="forbid")
    profile_id: str | None = Field(default=None, min_length=1, max_length=36)
    gross_g: Grams | None = None

    @model_validator(mode="after")
    def normalize_single(self):
        if self.profile_id is not None or self.gross_g is not None:
            if self.profile_id is None or self.gross_g is None or self.has_package_counts:
                raise ValueError("Provide one package measurement or a package list")
            self.package_measurements = [PackageMeasurement(profile_id=self.profile_id, gross_g=self.gross_g)]
        if not self.has_package_counts:
            raise ValueError("Enter at least one package count")
        return self


def profile_payload(profile: CountPackageProfile) -> dict:
    return {
        "id": profile.id,
        "package_label": profile.package_label,
        "label_net_unit": profile.label_net_unit,
        "created_at": profile.created_at.isoformat(),
        "density_verified": bool(profile.density_verified_at and profile.density_verified_by_user_id),
        **{field: str(value) if (value := getattr(profile, field)) is not None else None
           for field in ("full_gross_g", "label_net_quantity", "label_net_weight_g", "empty_tare_g", "density_g_per_ml")},
    }


def valid_package_base(unit: UnitOfMeasure) -> tuple[str, Decimal]:
    metric = METRIC.get(unit.code.upper())
    if metric is None:
        raise ValueError("Count this item directly in its stock unit; package weighing is for g, kg, mL, or L")
    return metric


def product_density(profile):
    if profile.label_net_weight_g is not None:
        return profile.label_net_weight_g / profile.label_net_quantity
    # Full and genuinely matching empty pack weights plus its printed volume
    # establish an item-specific measured conversion without staff entering it.
    if (profile.label_net_unit == "ml" and profile.full_gross_g is not None
            and profile.empty_tare_g is not None and profile.full_gross_g > profile.empty_tare_g):
        return (profile.full_gross_g - profile.empty_tare_g) / profile.label_net_quantity
    if isinstance(profile, CountPackageProfile) and not (profile.density_verified_at and profile.density_verified_by_user_id):
        return None  # Legacy estimates are retained but never converted without confirmation.
    return profile.density_g_per_ml


def label_weight_g(profile):
    if profile.label_net_unit == "g":
        return profile.label_net_quantity
    density = product_density(profile)
    if profile.label_net_unit == "ml" and density is not None:
        return (profile.label_net_weight_g if profile.label_net_weight_g is not None
                else profile.full_gross_g - profile.empty_tare_g
                if profile.full_gross_g is not None and profile.empty_tare_g is not None
                else profile.label_net_quantity * density)
    return None


def measured_content_g(profile: CountPackageProfile, gross_g: Decimal) -> Decimal:
    tare = profile.empty_tare_g
    if tare is None:
        label_weight = label_weight_g(profile)
        if profile.full_gross_g is None or label_weight is None:
            raise ValueError("This package needs a measured tare or a verified saved setup. Measure mL directly or report the actual grams for review.")
        tare = profile.full_gross_g - label_weight
    if gross_g < tare:
        raise ValueError("Measured weight is below the container tare; check the package and scale")
    if profile.full_gross_g is not None and gross_g > profile.full_gross_g:
        raise ValueError("Opened package weighs more than the saved full package; check the package and scale")
    return gross_g - tare


def package_total(db: Session, inputs: PackageInputs, *, item_id: str, location_id: str,
                  unit: UnitOfMeasure) -> tuple[Decimal, Decimal, list[dict]]:
    dimension, factor = valid_package_base(unit)
    measurement_ids = {p.profile_id for p in (inputs.package_measurements or [])}
    sealed_ids = {p.profile_id for p in (inputs.sealed_packages or [])}
    ids = measurement_ids | sealed_ids
    profiles = {row.id: row for row in db.scalars(select(CountPackageProfile).where(
        CountPackageProfile.id.in_(ids),
        CountPackageProfile.item_id == item_id,
        CountPackageProfile.location_id == location_id,
    ))}
    if profiles.keys() != ids:
        raise ValueError("Choose a saved profile for this exact item and location")
    total = checked_quantity(inputs.direct_quantity, unit.precision) or Decimal(0)
    opened_weight = Decimal(0)
    evidence = []
    for measurement in inputs.package_measurements or []:
        profile = profiles[measurement.profile_id]
        net_g = measured_content_g(profile, measurement.gross_g)
        opened_weight += net_g
        available = net_g
        if dimension == "volume":
            density = product_density(profile)
            if density is None:
                raise ValueError("Measure the actual liquid in mL/L or use a matching supervisor-verified setup. Report the actual grams for review if needed.")
            available /= density
        total += available / factor
        evidence.append({"profile": profile_payload(profile), "gross_g": str(measurement.gross_g), "net_weight_g": str(net_g)})
    for package in inputs.sealed_packages or []:
        profile = profiles[package.profile_id]
        if package.quantity == 0:
            continue
        if profile.label_net_quantity is None:
            raise ValueError("Sealed packages need the printed net label; otherwise count directly in the stock unit")
        available = profile.label_net_quantity
        if dimension == "mass" and profile.label_net_unit != "g":
            available = label_weight_g(profile)
        elif dimension == "volume" and profile.label_net_unit != "ml":
            density = product_density(profile)
            available = available / density if density is not None else None
        if available is None:
            raise ValueError("Measure in the stock unit or use a matching supervisor-verified setup. Report the actual measurement for review if needed.")
        total += available * package.quantity / factor
        evidence.append({"profile": profile_payload(profile), "sealed_quantity": package.quantity})
    rounded = total.quantize(Decimal(1).scaleb(-min(unit.precision, 4)), rounding=ROUND_HALF_UP)
    return checked_quantity(rounded, unit.precision), opened_weight, evidence
