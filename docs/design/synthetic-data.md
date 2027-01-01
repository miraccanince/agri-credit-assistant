# Synthetic data

Contract for the M2 generator: what a pack contains, which inconsistencies are planted, and how the ground truth records them. All data is synthetic and generated from one seed; all names are fictional.

```mermaid
flowchart LR
    S[seed] --> F[farm facts]
    F --> P[planting]
    P --> V[stated values]
    V --> D[documents]
    V --> G[ground_truth.json]
    F --> G
    P --> G
```

The generator builds true farm facts, applies the planted changes to get the stated values, renders the documents from the stated values, and writes the ground truth from all three.

## Set layout

One run writes one set. Applicant documents are per pack; bank and KYC sources are shared by the set, as a bank holds them for all customers.

```text
data/generated/seed-<seed>/
  bank_records.sqlite        transactions and existing loans, all farms
  company_register.json      owners and directors, all farms
  sanctions_list.csv         fictional names, some like an applicant's, missing birth dates
  packs/pack-01/ … pack-2000/
    application_form.pdf     requested amount, stated hectares, stated animals, declared loans
    permit.pdf               maximum animals
    machinery_list.pdf       items, values, total
    balance_sheet.pdf        including the machinery value
    parcel_list.xlsx         parcel id, hectares, crop, total
    animal_register.xlsx     counts by category, total
    ground_truth.json
```

## Values and units

- Money: whole euros, integers.
- Hectares: two decimals, compared as exact decimals, never as floats.
- Animals: integer counts by category (`dairy_cows`, `young_stock`, `calves`); the total is their sum.
- Ids: farm `F-001`, parcel `P-001-01`, loan `LN-0001`, transaction `TX-000001`, register entry `CR-0001`, sanctions entry `SL-0001`. All ids are unique across the set.

## Shared sources and keys

A pack is linked to its applicant's records in the shared sources by `farm_id` and `register_id`, both in `ground_truth.json`.

| Source | Records | Primary key | Applicant key |
|---|---|---|---|
| `bank_records.sqlite`, table `loans` | `loan_id`, `farm_id`, `principal_eur`, `start_date` | `loan_id` | `farm_id` |
| `bank_records.sqlite`, table `transactions` | `transaction_id`, `farm_id`, `date`, `amount_eur`, `description` | `transaction_id` | `farm_id` |
| `company_register.json` | one record per business: `register_id`, `farm_id`, `name`, `people` (name, birth date, role) | `register_id` | `farm_id` |
| `sanctions_list.csv` | `entry_id`, `name`, `birth_date` (may be empty), `country` | `entry_id` | none: matched on people's names |

- One applicant's bank records are the rows with its `farm_id`. Loans of other farms are never compared with this pack's declared loans.
- Dates are fixed calendar dates drawn from the seed, never the current date.

## Inconsistency catalogue (M2)

| Type | Compared values | Tolerance | Planted change |
|---|---|---|---|
| `hectares` | form stated hectares vs parcel list total | 0.50 ha | form stated hectares |
| `machinery` | machinery list total vs balance sheet machinery value | 1 % of the balance sheet machinery value | balance sheet machinery value |
| `animal_count` | form stated animals vs animal register total | 0 | form stated animals |
| `permit` | animal register total vs permit maximum | none above the maximum | permit maximum lowered |
| `undisclosed_loan` | bank loan ids vs form declared loan ids | exact id match | one bank loan left out of the form |

Each planted change touches one value, so a planted type never triggers another type.

- **Boundary rule:** a difference equal to the tolerance is inside it. A finding needs a difference strictly greater than the tolerance (`hectares`, `machinery`, `animal_count`), a register total strictly above the permit maximum (`permit`), or a bank loan id missing from the form (`undisclosed_loan`).
- **Machinery denominator:** the balance sheet machinery value `B`. With list total `L`, the check is inside tolerance when `100 × |L − B| ≤ B`, in integer euros. If `B` is 0, any non-zero `L` is a finding.
- **Loans:** every farm has at least one bank loan, and the form declares it with the same id (the clean match). `undisclosed_loan` removes one bank loan from the declared list; the farm then needs a second bank loan so a clean match remains.

## Near-misses

A near-miss is a planted difference that must not become a finding. It measures false alarms.

| Type | Near-miss |
|---|---|
| `hectares` | form stated hectares off by 0.01 to 0.50 ha |
| `machinery` | balance sheet value off by more than 0 and at most 1 % |
| `permit` | permit maximum lowered to equal the register total; only on farms whose maximum is above it, so the plant changes a value |
| `animal_count`, `undisclosed_loan` | none (zero tolerance) |

The boundary values (0.50 ha, exactly 1 %, total equal to maximum) appear at least once in the set.

## Pack mix

- 2,000 packs, planned in blocks of 20; the rules below hold in every block. A pack's documents, facts and plants do not depend on the number of packs, so a small set is the start of the full one. The shared sources do depend on it.
- In a block, packs with findings: 15, with 1 to 4 planted inconsistencies each (4 packs with 1, 4 with 2, 4 with 3, 3 with 4). Clean packs: 5, without findings.
- In a block, every type is planted as a finding at least 3 times.
- Near-misses appear in clean packs and in packs with findings; each near-miss type at least 3 times. A near-miss never shares a type with a finding in the same pack.
- Which pack gets which plants is drawn from the seed under these constraints.

## Ground-truth schema

`ground_truth.json`, one per pack:

- `schema_version`, `seed`, `pack_id`, `farm_id`.
- `facts`: the true farm facts before planting.
- `stated`: every value written to a source, as it appears there, with its location (the example shows three). `key` names the value; `source` gives the file and the location: `page` and `table` with `row` and `column` for PDFs, `sheet` and `cell` for Excel, `table`, `key` (primary key value) and `column` for SQLite, `record` (`register_id`) and `field` for JSON, `row` (`entry_id`) and `column` for CSV. From the shared files, only the applicant's own records are included: its bank rows, its register record and the sanctions rows that near-match its people. Shared files are named relative to the set folder.
- `planted`: each planted change with `type`, `kind` (`finding` or `near_miss`), the compared `stated` keys, their `values`, the `difference` and the `tolerance`.
  - `difference` is absolute, in the unit of the values. For `permit` it is register total minus maximum.
  - `machinery`: `tolerance` is 1 % of the balance sheet value, as a two-decimal string.
  - `undisclosed_loan`: `compared` is the bank loan id key, `difference` the number of bank loan ids missing from the form (1), `tolerance` 0. A second loan needed for the clean match is part of `facts` and the bank records.
- `kyc`: the farm's owners and directors, and the [planted list entries](#sanctions-list) with their names. `matches` names the person, `birth_date` is null when the list has none, `same_person` tells whether the entry is about this person, and `expected` is the outcome the check should give. A row is listed for every farm with a person of that name.

```json
{
  "schema_version": 2,
  "seed": 42,
  "pack_id": "pack-07",
  "farm_id": "F-007",
  "facts": {
    "business": {"name": "Brookfield Farm Ltd", "register_id": "CR-0007"},
    "owners": [{"name": "Hana Verlin", "birth_date": "1971-04-02", "role": "owner"}],
    "parcels": [{"id": "P-007-01", "hectares": "30.10", "crop": "wheat"},
                {"id": "P-007-02", "hectares": "22.20", "crop": "grass"}],
    "animals": {"dairy_cows": 120, "young_stock": 40, "calves": 25},
    "permit_max_animals": 200,
    "machinery": [{"item": "Tractor", "value_eur": 85000}],
    "balance_sheet": {"machinery_value_eur": 85000},
    "loans": [{"id": "LN-0012", "principal_eur": 250000, "start_date": "2019-03-01"}],
    "requested_amount_eur": 400000
  },
  "stated": [
    {"key": "form.stated_hectares", "value": "60.00",
     "source": {"file": "application_form.pdf", "page": 1, "table": "summary", "row": 2, "column": "value"}},
    {"key": "parcel_list.total_hectares", "value": "52.30",
     "source": {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B5"}},
    {"key": "bank.loans.LN-0012.principal_eur", "value": 250000,
     "source": {"file": "bank_records.sqlite", "table": "loans", "key": "LN-0012", "column": "principal_eur"}}
  ],
  "planted": [
    {"type": "hectares", "kind": "finding",
     "compared": ["form.stated_hectares", "parcel_list.total_hectares"],
     "values": ["60.00", "52.30"], "difference": "7.70", "tolerance": "0.50"}
  ],
  "kyc": {
    "people": ["Hana Verlin"],
    "sanctions_rows": [{"entry_id": "SL-0014", "name": "Hana Verllin", "birth_date": null,
                        "matches": "Hana Verlin", "same_person": true,
                        "expected": "needs_review"}]
  }
}
```

Hectares and other decimals are strings, so JSON never rounds them.

## Sanctions list

500 unrelated entries, whose names are far from every applicant's, and one planted entry per 100 farms (at least six). The planted entries take these cases in turn:

| Listed name | Listed birth date | About the applicant's person | Expected |
|---|---|---|---|
| same | same | yes | `match` |
| misspelled | same | yes | `match` |
| misspelled | none | yes | `needs_review` |
| misspelled | day and month swapped, or another year | yes | `needs_review` |
| same | year, month and day differ | no | `no_match` |
| misspelled | year, month and day differ | no | `no_match` |

- Misspelled means one letter of the surname doubled or two neighbours swapped.
- **Namesakes:** the generator has 192 full names, so about 15 of the 2,991 people in the full set share each name. A planted entry is therefore also listed for the target's namesakes, with `same_person` false and expected `no_match`, or `needs_review` when the entry has no birth date.
- With 2,000 applications, 20 entries are planted; 299 people have a name like one of them and 66 are expected to need a person's attention (`match` or `needs_review`).

## Templates

`generate_packs.py --template NAME` writes the same facts in other documents to `seed-<seed>-NAME/`. The ground truth gives the location of every value in that template; table and column names in a location stay the standard ones.

| Template | Difference |
|---|---|
| `standard` | none; the set that all other results use |
| `relabelled` | other words for every heading, column and label |
| `reordered` | tables, rows and columns in the opposite order; a total stays last |
| `two-pages` | in each PDF, the last table with two or more rows continues on a second page with its header repeated |

## Determinism

- One seed per run. All randomness comes from `random.Random`, seeded per pack from the run seed and the pack number.
- No wall-clock values in any file. Fixed metadata where libraries write it (PDF invariant mode, fixed workbook properties).
- JSON written with sorted keys, two-space indent and a final newline. CSV and SQLite rows written in id order.
- Two runs with the same seed and locked dependencies give byte-identical files.

## Deferred

- Barn capacity: M6, where the barn drawing is the only source of animal places.
- Scanned documents and layout variation: later milestones.
