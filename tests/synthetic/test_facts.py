import json
from itertools import combinations

from agri_credit.synthetic.facts import ANIMAL_CATEGORIES, MACHINERY_TOTAL_DIVISOR, generate_farm
from agri_credit.synthetic.ground_truth import ground_truth, write_ground_truth


def write(tmp_path, seed, pack_number, name="ground_truth.json"):
    path = tmp_path / name
    write_ground_truth(ground_truth(generate_farm(seed, pack_number), seed, pack_number), path)
    return path


def test_same_seed_writes_identical_bytes(tmp_path):
    first = write(tmp_path, 42, 7, "a.json")
    second = write(tmp_path, 42, 7, "b.json")
    assert first.read_bytes() == second.read_bytes()


def test_different_seeds_give_different_farms():
    farms = [generate_farm(seed, 7) for seed in range(10)]
    assert all(a != b for a, b in combinations(farms, 2))


def test_different_packs_in_one_set_have_unique_ids():
    farms = [generate_farm(42, number) for number in range(1, 21)]
    for ids in (
        [farm.farm_id for farm in farms],
        [farm.business.register_id for farm in farms],
        [parcel.id for farm in farms for parcel in farm.parcels],
        [loan.id for farm in farms for loan in farm.loans],
    ):
        assert len(ids) == len(set(ids))


def test_generated_farms_are_consistent():
    for seed in range(50):
        farm = generate_farm(seed, 1)
        assert farm.balance_sheet.machinery_value_eur == farm.machinery_total_eur
        assert farm.total_animals <= farm.permit_max_animals
        assert set(farm.animals) == set(ANIMAL_CATEGORIES)
        assert farm.loans, "every farm has at least one bank loan"
        assert all(
            parcel.hectares == parcel.hectares.quantize(parcel.hectares) for parcel in farm.parcels
        )
        assert 1 <= len(farm.owners) <= 2


def test_ground_truth_follows_the_schema(tmp_path):
    data = json.loads(write(tmp_path, 42, 7).read_text(encoding="utf-8"))

    assert set(data) == {
        "schema_version",
        "seed",
        "pack_id",
        "farm_id",
        "facts",
        "stated",
        "planted",
        "kyc",
    }
    assert (data["seed"], data["pack_id"], data["farm_id"]) == (42, "pack-07", "F-007")
    assert set(data["facts"]) == {
        "business",
        "owners",
        "parcels",
        "animals",
        "permit_max_animals",
        "machinery",
        "balance_sheet",
        "loans",
        "requested_amount_eur",
    }
    assert data["facts"]["business"]["register_id"] == "CR-0007"
    assert all(loan["id"].startswith("LN-07") for loan in data["facts"]["loans"])
    hectares = [parcel["hectares"] for parcel in data["facts"]["parcels"]]
    assert all(isinstance(value, str) and len(value.split(".")[1]) == 2 for value in hectares)
    assert data["kyc"]["people"] == [owner["name"] for owner in data["facts"]["owners"]]


def test_every_farm_supports_the_exact_one_percent_machinery_boundary():
    for seed in (0, 42):
        for pack_number in range(1, 21):
            total = generate_farm(seed, pack_number).machinery_total_eur
            assert total % MACHINERY_TOTAL_DIVISOR == 0
            boundary_balance = total - total // MACHINERY_TOTAL_DIVISOR
            assert 100 * abs(total - boundary_balance) == boundary_balance
