"""True farm facts for one pack, generated from the run seed and the pack number."""

import random
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from agri_credit.synthetic import names

ANIMAL_CATEGORIES = ("dairy_cows", "young_stock", "calves")

# The machinery total is a multiple of 101, so lowering the balance sheet value by
# total / 101 gives a difference of exactly 1 % of it in whole euros: the boundary near-miss.
MACHINERY_TOTAL_DIVISOR = 101


@dataclass(frozen=True)
class Person:
    name: str
    birth_date: str
    role: str


@dataclass(frozen=True)
class Business:
    name: str
    register_id: str


@dataclass(frozen=True)
class Parcel:
    id: str
    hectares: Decimal
    crop: str


@dataclass(frozen=True)
class MachineryItem:
    item: str
    value_eur: int


@dataclass(frozen=True)
class BalanceSheet:
    machinery_value_eur: int


@dataclass(frozen=True)
class Loan:
    id: str
    principal_eur: int
    start_date: str


@dataclass(frozen=True)
class Farm:
    farm_id: str
    business: Business
    owners: tuple[Person, ...]
    parcels: tuple[Parcel, ...]
    animals: dict[str, int]
    permit_max_animals: int
    machinery: tuple[MachineryItem, ...]
    balance_sheet: BalanceSheet
    loans: tuple[Loan, ...]
    requested_amount_eur: int

    @property
    def total_hectares(self) -> Decimal:
        return sum((parcel.hectares for parcel in self.parcels), Decimal("0.00"))

    @property
    def total_animals(self) -> int:
        return sum(self.animals.values())

    @property
    def machinery_total_eur(self) -> int:
        return sum(item.value_eur for item in self.machinery)


def pack_rng(seed: int, pack_number: int) -> random.Random:
    return random.Random(f"{seed}-{pack_number}")


def generate_farm(seed: int, pack_number: int) -> Farm:
    """One internally consistent farm: every total the checks compare agrees."""
    rng = pack_rng(seed, pack_number)
    surname = rng.choice(names.SURNAMES)
    owner_count = rng.randint(1, 2)

    animals = {
        "dairy_cows": rng.randint(40, 200),
        "young_stock": rng.randint(10, 80),
        "calves": rng.randint(5, 50),
    }
    machinery = _machinery(rng)
    return Farm(
        farm_id=f"F-{pack_number:03d}",
        business=Business(
            name=f"{rng.choice(names.FARM_NAME_PARTS)} {rng.choice(names.BUSINESS_SUFFIXES)}",
            register_id=f"CR-{pack_number:04d}",
        ),
        owners=tuple(
            Person(
                name=f"{first} {surname}",
                birth_date=random_date(rng, date(1950, 1, 1), date(1995, 12, 31)),
                role=role,
            )
            for first, role in zip(
                rng.sample(names.FIRST_NAMES, owner_count),
                ("owner", "director")[:owner_count],
                strict=True,
            )
        ),
        parcels=tuple(
            Parcel(
                id=f"P-{pack_number:03d}-{number:02d}",
                hectares=Decimal(rng.randint(200, 4000)) / 100,
                crop=rng.choice(names.CROPS),
            )
            for number in range(1, rng.randint(3, 8) + 1)
        ),
        animals=animals,
        permit_max_animals=sum(animals.values()) + rng.randint(0, 40),
        machinery=machinery,
        balance_sheet=BalanceSheet(machinery_value_eur=sum(m.value_eur for m in machinery)),
        loans=tuple(new_loan(rng, pack_number, n) for n in range(1, rng.randint(1, 3) + 1)),
        requested_amount_eur=rng.randrange(50_000, 1_000_000, 5_000),
    )


def new_loan(rng: random.Random, pack_number: int, number: int) -> Loan:
    return Loan(
        id=f"LN-{pack_number:02d}{number:02d}",
        principal_eur=rng.randrange(20_000, 600_000, 1_000),
        start_date=random_date(rng, date(2010, 1, 1), date(2025, 12, 31)),
    )


def _machinery(rng: random.Random) -> tuple[MachineryItem, ...]:
    items = rng.sample(names.MACHINERY_ITEMS, rng.randint(2, 5))
    values = [rng.randrange(5_000, 150_000, 500) for _ in items]
    values[-1] += -sum(values) % MACHINERY_TOTAL_DIVISOR
    return tuple(
        MachineryItem(item=item, value_eur=value) for item, value in zip(items, values, strict=True)
    )


def random_date(rng: random.Random, first: date, last: date) -> str:
    """A fixed calendar date from the seed, as an ISO string."""
    return date.fromordinal(rng.randint(first.toordinal(), last.toordinal())).isoformat()
