import pytest

from agri_credit.kyc.check import check_applicant, check_person, one_slip

HANA = {"name": "Hana Verlin", "birth_date": "1971-04-02", "role": "owner"}
REGISTER = {"CR-0007": {"register_id": "CR-0007", "name": "Brookfield Farm Ltd", "people": [HANA]}}


def entry(name, birth_date, entry_id="SL-0001"):
    return {"entry_id": entry_id, "name": name, "birth_date": birth_date, "country": "Aldoria"}


@pytest.mark.parametrize(
    ("name", "birth_date", "outcome", "reason"),
    [
        ("Hana Verlin", "1971-04-02", "match", "same name, same birth date"),
        ("Hanna Verlin", "1971-04-02", "match", "similar name, same birth date"),
        ("Hana Vrelin", "1971-04-02", "match", "similar name, same birth date"),
        ("Hana Verlin", "", "needs_review", "same name, no usable birth date on the list"),
        ("Hana Verlin", "1971", "needs_review", "same name, no usable birth date on the list"),
        ("Hana Verlin", "1971-02-04", "needs_review", "same name, nearly the same birth date"),
        ("Hana Verllin", "1970-04-02", "needs_review", "similar name, nearly the same birth date"),
        ("Hana Verlin", "1985-11-20", "no_match", "same name, another birth date"),
        ("Hana Verlinn", "1985-11-20", "no_match", "similar name, another birth date"),
    ],
)
def test_the_birth_date_decides_a_similar_name(name, birth_date, outcome, reason):
    result = check_person(HANA, [entry("Arvid Jaskow", "1971-04-02"), entry(name, birth_date)])
    assert result["outcome"] == outcome
    assert result["reason"] == f"SL-0001: {reason}"
    assert [e["name"] for e in result["entries"]] == [name]
    assert result["entries"][0]["source"] == {"file": "sanctions_list.csv", "row": "SL-0001"}


@pytest.mark.parametrize("name", ["VERLIN, Hana", "Hána Verlin", " hana  verlin "])
def test_order_case_accents_and_spaces_do_not_matter(name):
    result = check_person(HANA, [entry(name, "1971-04-02")])
    assert result["reason"] == "SL-0001: same name, same birth date"


@pytest.mark.parametrize("name", ["Arvid Jaskow", "Hana Tolhuis", "Ilse Verlin", "Verlin", ""])
def test_an_unrelated_name_with_the_same_birth_date_is_no_match(name):
    result = check_person(HANA, [entry(name, "1971-04-02")])
    assert result == {
        "outcome": "no_match",
        "reason": "no similar name on the list",
        "entries": [],
    }


def test_a_missing_birth_date_in_the_register_needs_review():
    result = check_person({**HANA, "birth_date": None}, [entry("Hana Verlin", "1971-04-02")])
    assert result["outcome"] == "needs_review"
    assert result["reason"] == "SL-0001: same name, no usable birth date in the register"


def test_the_most_serious_entry_decides_and_the_others_stay_visible():
    entries = [
        entry("Hana Verlin", "1985-11-20", "SL-0001"),
        entry("Hana Verlin", "", "SL-0002"),
        entry("Hana Verlinn", "1971-04-02", "SL-0003"),
    ]
    result = check_person(HANA, entries)
    assert result["outcome"] == "match" and result["reason"].startswith("SL-0003")
    assert [e["entry_id"] for e in result["entries"]] == ["SL-0003", "SL-0002", "SL-0001"]


def test_an_applicant_gets_one_outcome_per_person_with_the_register_entry():
    result = check_applicant("CR-0007", "Brookfield Farm Ltd", REGISTER, [])
    assert result["outcome"] == "no_match" and result["register_problem"] is None
    (person,) = result["people"]
    assert person["name"] == "Hana Verlin" and person["outcome"] == "no_match"
    assert person["source"] == {
        "file": "company_register.json",
        "record": "CR-0007",
        "field": "people.0",
    }


@pytest.mark.parametrize(
    ("register_id", "name", "problem"),
    [
        (None, "Brookfield Farm Ltd", "the register id could not be read from the application"),
        ("CR-9999", "Brookfield Farm Ltd", "CR-9999 is not in the company register"),
        ("CR-0007", "Oakridge Agri Ltd", "the register has CR-0007 as Brookfield Farm Ltd"),
        ("CR-0007", None, "the register has CR-0007 as Brookfield Farm Ltd"),
    ],
)
def test_an_unconfirmed_applicant_needs_review_without_people_or_hits(register_id, name, problem):
    result = check_applicant(register_id, name, REGISTER, [entry("Hana Verlin", "1971-04-02")])
    assert result == {
        "register_id": register_id,
        "business_name": name,
        "register_problem": problem,
        "outcome": "needs_review",
        "people": [],
    }


def test_a_register_record_without_people_needs_review():
    register = {"CR-0007": {**REGISTER["CR-0007"], "people": []}}
    result = check_applicant("CR-0007", "Brookfield Farm Ltd", register, [])
    assert result["register_problem"] == "the register names nobody for CR-0007"
    assert result["outcome"] == "needs_review"


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("verlin", "verlin", True),
        ("verlin", "verllin", True),
        ("verlin", "verli", True),
        ("verlin", "berlin", True),
        ("verlin", "evrlin", True),
        ("verlin", "verlni", True),
        ("verlin", "vrelni", False),
        ("daan", "saar", False),
        ("verlin", "verllinn", False),
        ("a", "", True),
    ],
)
def test_one_slip(a, b, same):
    assert one_slip(a, b) is same and one_slip(b, a) is same
