from collections import Counter

import pytest

from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.planting import (
    FINDING,
    NEAR_MISS,
    NEAR_MISS_TYPES,
    TYPES,
    Plant,
    plan_set,
    plant,
)


@pytest.mark.parametrize("seed", range(10))
def test_plan_follows_the_pack_mix(seed):
    plan = plan_set(seed)
    findings = [[p.type for p in plants if p.kind == FINDING] for plants in plan]
    near_misses = [[p.type for p in plants if p.kind == NEAR_MISS] for plants in plan]

    assert len(plan) == 20
    assert Counter(len(found) for found in findings) == {0: 5, 1: 4, 2: 4, 3: 4, 4: 3}
    assert all(sum(t in found for found in findings) >= 3 for t in TYPES)
    assert all(sum(t in near for near in near_misses) >= 3 for t in NEAR_MISS_TYPES)
    assert any(near for found, near in zip(findings, near_misses, strict=True) if not found)
    assert any(near for found, near in zip(findings, near_misses, strict=True) if found)
    for found, near in zip(findings, near_misses, strict=True):
        assert len(set(found)) == len(found)
        assert not set(found) & set(near)
    boundaries = [p.type for plants in plan for p in plants if p.boundary]
    assert sorted(boundaries) == sorted(NEAR_MISS_TYPES)


def test_same_seed_gives_the_same_plan():
    assert plan_set(42) == plan_set(42)
    assert plan_set(42) != plan_set(43)


def test_planting_leaves_the_facts_unchanged():
    farm = generate_farm(42, 3)
    plants = tuple(Plant(t, FINDING) for t in TYPES)

    pack = plant(42, 3, farm, plants)

    assert pack.facts.machinery == farm.machinery
    assert pack.facts.balance_sheet == farm.balance_sheet
    assert pack.facts.permit_max_animals == farm.permit_max_animals
    assert [record["type"] for record in pack.planted] == list(TYPES)


def test_undisclosed_loan_keeps_a_declared_loan():
    number = next(n for n in range(1, 100) if len(generate_farm(42, n).loans) == 1)
    farm = generate_farm(42, number)

    pack = plant(42, number, farm, (Plant("undisclosed_loan", FINDING),))

    assert len(pack.facts.loans) == 2
    assert len(pack.form.declared_loans) == 1
    assert set(pack.form.declared_loans) < set(pack.facts.loans)
