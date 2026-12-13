from agri_credit.evaluation.findings import DECLARED_LOANS, score

FORM = {"file": "application_form.pdf", "page": 1, "table": "summary", "row": 2, "column": "value"}
PARCELS = {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B9"}
BANK = {"file": "bank_records.sqlite", "table": "loans", "key": "LN-0402", "column": "loan_id"}
STATED = [
    {"key": "form.stated_hectares", "value": "60.00", "source": FORM},
    {"key": "parcel_list.total_hectares", "value": "52.30", "source": PARCELS},
    {"key": "bank.loans.LN-0402.loan_id", "value": "LN-0402", "source": BANK},
]
HECTARES = {
    "type": "hectares",
    "compared": ["form.stated_hectares", "parcel_list.total_hectares"],
    "values": ["60.00", "52.30"],
    "difference": "7.70",
    "tolerance": "0.50",
}
LOAN = {
    "type": "undisclosed_loan",
    "kind": "finding",
    "compared": ["bank.loans.LN-0402.loan_id"],
    "values": ["LN-0402"],
    "difference": 1,
    "tolerance": 0,
}


def truth(*planted):
    return {"stated": STATED, "planted": list(planted)}


def found(pack, type_, values, difference, sources):
    return {"pack": pack, "type": type_, "values": values, "difference": difference,
            "sources": sources}  # fmt: skip


def test_a_near_miss_false_alarm_is_counted_once_and_in_its_subset():
    truths = {
        "pack-01": truth({**HECTARES, "kind": "near_miss", "values": ["60.00", "59.50"]}),
        "pack-02": truth({**HECTARES, "kind": "finding"}),
    }
    findings = [found("pack-01", "hectares", ["60.00", "59.50"], "0.50", [FORM, PARCELS])]

    result = score(truths, findings)

    alarms = result["false_alarms"]
    assert alarms["per_pack"]["pack-01"] == {"clean": True, "false_alarms": 1, "near_miss": 1}
    assert alarms["clean_packs"] == alarms["total"] == {"false_alarms": 1, "near_miss": 1}
    assert alarms["packs_with_findings"] == {"false_alarms": 0, "near_miss": 0}
    assert result["recall"]["hectares"] == {"planted": 1, "found": 0, "recall": 0.0}
    assert result["recall"]["permit"] == {"planted": 0, "found": 0, "recall": None}
    assert result["issues"]["missed"] == [{"pack": "pack-02", "type": "hectares"}]


def test_a_duplicate_is_counted_apart_and_never_as_a_false_alarm():
    truths = {"pack-01": truth({**HECTARES, "kind": "finding"})}
    first = found("pack-01", "hectares", ["60.00", "52.30"], "7.70", [PARCELS, FORM])
    findings = [first, {**first, "difference": "1.00"}]

    result = score(truths, findings)

    assert result["true_positives"] == 1
    assert result["duplicates"] == 1
    assert result["false_alarms"]["total"] == {"false_alarms": 0, "near_miss": 0}
    assert result["source_correctness"] == 1.0  # order of sources is ignored
    assert result["value_mismatches"] == 0  # only the first finding is scored


def test_undisclosed_loan_evidence_is_the_bank_row_plus_the_declared_loans_table():
    truths = {"pack-04": truth(LOAN), "pack-05": truth(LOAN)}
    findings = [
        found("pack-04", "undisclosed_loan", ["LN-0402"], 1, [DECLARED_LOANS, BANK]),
        found("pack-05", "undisclosed_loan", ["LN-0402"], 1, [BANK]),
    ]

    result = score(truths, findings)

    assert result["recall"]["undisclosed_loan"]["recall"] == 1.0
    assert result["source_correctness"] == 0.5
    assert [e["pack"] for e in result["issues"]["source_errors"]] == ["pack-05"]


def test_values_and_difference_must_equal_the_planted_ones_including_type():
    truths = {"pack-01": truth({**HECTARES, "kind": "finding"})}
    findings = [found("pack-01", "hectares", ["60.00", "52.30"], 7.7, [FORM, PARCELS])]

    result = score(truths, findings)

    assert result["value_mismatches"] == 1
    assert result["source_correctness"] == 1.0


def test_no_true_positives_leaves_source_correctness_undefined():
    result = score({"pack-01": truth()}, [])

    assert result["true_positives"] == 0
    assert result["source_correctness"] is None
