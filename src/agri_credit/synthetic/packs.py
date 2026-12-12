"""One evaluation set: the shared bank and KYC sources plus every pack's documents and truth."""

from pathlib import Path

from agri_credit.synthetic.bank import write_bank_records
from agri_credit.synthetic.excel import write_animal_register, write_parcel_list
from agri_credit.synthetic.facts import generate_farm
from agri_credit.synthetic.ground_truth import ground_truth, write_ground_truth
from agri_credit.synthetic.kyc import write_company_register, write_sanctions_list
from agri_credit.synthetic.pdf import (
    write_application_form,
    write_balance_sheet,
    write_machinery_list,
    write_permit,
)
from agri_credit.synthetic.planting import FINDING_COUNTS, plan_set, plant

GROUND_TRUTH = "ground_truth.json"
PACK_COUNT = len(FINDING_COUNTS)


def set_folder(seed: int, out: Path) -> Path:
    return out / f"seed-{seed}"


def pack_folder(folder: Path, pack_number: int) -> Path:
    return folder / "packs" / f"pack-{pack_number:02d}"


def write_set(seed: int, out: Path) -> Path:
    """Write the set for `seed` under `out`; the same seed always gives the same bytes."""
    farms = [generate_farm(seed, number) for number in range(1, PACK_COUNT + 1)]
    packs = [
        plant(seed, number, farm, plants)
        for number, (farm, plants) in enumerate(
            zip(farms, plan_set(seed, farms), strict=True), start=1
        )
    ]
    folder = set_folder(seed, out)
    folder.mkdir(parents=True, exist_ok=True)
    # The bank and the register hold the true records, whatever the documents state.
    true_farms = [pack.facts for pack in packs]
    bank = write_bank_records(seed, true_farms, folder)
    register = write_company_register(true_farms, folder)
    sanctions, sanctions_rows = write_sanctions_list(seed, true_farms, folder)

    for number, pack in enumerate(packs, start=1):
        documents = pack_folder(folder, number)
        documents.mkdir(parents=True, exist_ok=True)
        farm, farm_id = pack.stated, pack.stated.farm_id
        truth = ground_truth(pack.facts, seed, number)
        truth["stated"] = [
            *write_application_form(farm, pack.form, documents),
            *write_permit(farm, documents),
            *write_machinery_list(farm, documents),
            *write_balance_sheet(farm, documents),
            *write_parcel_list(farm, documents),
            *write_animal_register(farm, documents),
            *bank[farm_id],
            *register[farm_id],
            *sanctions[farm_id],
        ]
        truth["planted"] = pack.planted
        truth["kyc"]["sanctions_rows"] = sanctions_rows[farm_id]
        write_ground_truth(truth, documents / GROUND_TRUTH)
    return folder
