"""Planted inconsistencies and near-misses, and which pack gets which.

Rules: docs/design/synthetic-data.md (inconsistency catalogue, near-misses, pack mix).
"""

import random
from dataclasses import dataclass, replace
from decimal import Decimal

from agri_credit.synthetic.facts import BalanceSheet, Farm, new_loan
from agri_credit.synthetic.pdf import ApplicationForm, application_form

TYPES = ("hectares", "machinery", "animal_count", "permit", "undisclosed_loan")
NEAR_MISS_TYPES = ("hectares", "machinery", "permit")
FINDING_COUNTS = (0,) * 5 + (1,) * 4 + (2,) * 4 + (3,) * 4 + (4,) * 3
BLOCK = len(FINDING_COUNTS)  # packs per pack mix
MIN_PER_TYPE = 3
NEAR_MISS_CHANCE = 0.4
HECTARES_TOLERANCE = Decimal("0.50")
FINDING = "finding"
NEAR_MISS = "near_miss"


@dataclass(frozen=True)
class Plant:
    type: str
    kind: str
    boundary: bool = False  # near-miss exactly at the tolerance


@dataclass(frozen=True)
class PlantedPack:
    facts: Farm  # the true farm, written to `facts` and the shared sources
    stated: Farm  # the farm as its own documents state it
    form: ApplicationForm
    planted: list[dict]


def plan_set(seed: int, farms: list[Farm]) -> list[tuple[Plant, ...]]:
    """The plants of every farm's pack, planned in blocks of `BLOCK` packs that each hold the
    pack mix. A block does not depend on the ones after it, so a larger set starts with the
    packs of a smaller one."""
    plan = []
    for start in range(0, len(farms), BLOCK):
        name = f"{seed}-plan-{start // BLOCK}" if start else f"{seed}-plan"
        plan += _plan_block(random.Random(name), farms[start : start + BLOCK])
    return plan


def _plan_block(rng: random.Random, farms: list[Farm]) -> list[tuple[Plant, ...]]:
    """Drawn until the pack mix rules hold.

    The first near-miss of each type sits exactly on the tolerance. A permit near-miss needs a
    permit maximum above the animal total, or setting it equal would change nothing.
    """
    while True:
        counts = list(FINDING_COUNTS)
        rng.shuffle(counts)
        findings = [sorted(rng.sample(TYPES, count), key=TYPES.index) for count in counts]
        near_misses = [
            [
                t
                for t in NEAR_MISS_TYPES
                if t not in found
                and (t != "permit" or farm.permit_max_animals > farm.total_animals)
                and rng.random() < NEAR_MISS_CHANCE
            ]
            for found, farm in zip(findings, farms, strict=True)
        ]
        if _mix_holds(findings, near_misses):
            break

    boundaries_left = set(NEAR_MISS_TYPES)
    plan = []
    for found, near in zip(findings, near_misses, strict=True):
        plants = [Plant(t, FINDING) for t in found]
        for t in near:
            plants.append(Plant(t, NEAR_MISS, boundary=t in boundaries_left))
            boundaries_left.discard(t)
        plan.append(tuple(plants))
    return plan


def plant(seed: int, pack_number: int, farm: Farm, plants: tuple[Plant, ...]) -> PlantedPack:
    """Change one stated value per plant. The facts change only to add a loan (see below)."""
    rng = random.Random(f"{seed}-{pack_number}-plant")
    if Plant("undisclosed_loan", FINDING) in plants and len(farm.loans) < 2:
        # A clean declared loan must remain next to the undisclosed one.
        farm = replace(farm, loans=(*farm.loans, new_loan(rng, pack_number, len(farm.loans) + 1)))

    pack = PlantedPack(facts=farm, stated=farm, form=application_form(farm), planted=[])
    for item in plants:
        pack = PLANTERS[item.type](rng, item, pack)
    return pack


def _hectares(rng: random.Random, item: Plant, pack: PlantedPack) -> PlantedPack:
    total = pack.stated.total_hectares
    if item.kind == NEAR_MISS:
        difference = HECTARES_TOLERANCE if item.boundary else Decimal(rng.randint(1, 49)) / 100
    else:
        difference = Decimal(rng.randint(51, 1000)) / 100
    sign = 1 if rng.random() < 0.5 or total - difference <= 0 else -1
    value = total + sign * difference
    return _with(
        pack,
        item,
        ("form.stated_hectares", "parcel_list.total_hectares"),
        (f"{value:.2f}", f"{total:.2f}"),
        f"{difference:.2f}",
        f"{HECTARES_TOLERANCE:.2f}",
        form=replace(pack.form, stated_hectares=value),
    )


def _machinery(rng: random.Random, item: Plant, pack: PlantedPack) -> PlantedPack:
    """Changes the balance sheet value B; the list total L is a multiple of 101 (see facts)."""
    total = pack.stated.machinery_total_eur
    one_percent_step = total // 101  # L - step is a B with 100 * step == B: the boundary
    if item.kind == NEAR_MISS:
        difference = one_percent_step if item.boundary else rng.randint(1, one_percent_step - 1)
        value = total - difference
    else:
        difference = rng.randint(2 * one_percent_step, total // 4)
        value = total + rng.choice((1, -1)) * difference
    return _with(
        pack,
        item,
        ("machinery_list.total_eur", "balance_sheet.machinery_value_eur"),
        (total, value),
        difference,
        f"{Decimal(value) / 100:.2f}",
        stated=replace(pack.stated, balance_sheet=BalanceSheet(machinery_value_eur=value)),
    )


def _animal_count(rng: random.Random, item: Plant, pack: PlantedPack) -> PlantedPack:
    total = pack.stated.total_animals
    difference = rng.randint(1, 20)
    value = total + rng.choice((1, -1)) * difference
    return _with(
        pack,
        item,
        ("form.stated_animals", "animal_register.total_animals"),
        (value, total),
        difference,
        0,
        form=replace(pack.form, stated_animals=value),
    )


def _permit(rng: random.Random, item: Plant, pack: PlantedPack) -> PlantedPack:
    total = pack.stated.total_animals
    difference = 0 if item.kind == NEAR_MISS else rng.randint(1, 20)
    value = total - difference
    return _with(
        pack,
        item,
        ("animal_register.total_animals", "permit.max_animals"),
        (total, value),
        difference,
        0,
        stated=replace(pack.stated, permit_max_animals=value),
    )


def _undisclosed_loan(rng: random.Random, item: Plant, pack: PlantedPack) -> PlantedPack:
    """Difference: the number of bank loan ids missing from the form."""
    loan = rng.choice(pack.form.declared_loans)
    declared = tuple(other for other in pack.form.declared_loans if other != loan)
    return _with(
        pack,
        item,
        (f"bank.loans.{loan.id}.loan_id",),
        (loan.id,),
        1,
        0,
        form=replace(pack.form, declared_loans=declared),
    )


PLANTERS = {
    "hectares": _hectares,
    "machinery": _machinery,
    "animal_count": _animal_count,
    "permit": _permit,
    "undisclosed_loan": _undisclosed_loan,
}


def _with(pack, item, compared, values, difference, tolerance, **changes) -> PlantedPack:
    record = {
        "type": item.type,
        "kind": item.kind,
        "compared": list(compared),
        "values": list(values),
        "difference": difference,
        "tolerance": tolerance,
    }
    return replace(pack, planted=[*pack.planted, record], **changes)


def _mix_holds(findings: list[list[str]], near_misses: list[list[str]]) -> bool:
    def least(groups: list[list[str]], types: tuple[str, ...]) -> int:
        return min(sum(t in group for group in groups) for t in types)

    pairs = list(zip(findings, near_misses, strict=True))
    return (
        least(findings, TYPES) >= MIN_PER_TYPE
        and least(near_misses, NEAR_MISS_TYPES) >= MIN_PER_TYPE
        and any(near for found, near in pairs if not found)
        and any(near for found, near in pairs if found)
    )
