# Extraction, ingestion and scoring

Contract for M3: how a generated set is extracted, ingested into SQLite, checked by the rule baseline and scored against its ground truth. The set itself is defined in [synthetic data](synthetic-data.md).

```mermaid
flowchart LR
    D[pack PDF and Excel files] --> X[extract]
    X --> I[validate and ingest]
    I --> DB[(packs.sqlite)]
    DB --> R[rule checks]
    B[(bank_records.sqlite)] --> R
    R --> F[findings.json]
    DB --> E[evaluate]
    F --> E
    G[ground_truth.json] --> E
    E --> Rep[reports]
```

## Commands

Run in this order over one generated set (`data/generated/seed-<seed>/`).

| Step | Command | Writes |
|---|---|---|
| 1 | `scripts/ingest_packs.py --set DIR --db PATH` | `packs.sqlite`: extracted values with sources and relationships |
| 2 | `scripts/run_rules.py --set DIR --db PATH --out FILE` | `findings.json` |
| 3 | `scripts/evaluate.py --set DIR --db PATH --findings FILE --out DIR` | `extraction_report` and `findings_report`, each as JSON and Markdown |

## Data boundary

Only evaluation reads the ground truth. Steps 1 and 2 must give the same output with every `ground_truth.json` removed.

| Step | Reads | Never reads |
|---|---|---|
| Extraction | the pack's PDF and Excel files | `ground_truth.json`, shared files |
| Ingestion | extracted records | `ground_truth.json` |
| Rule execution | `packs.sqlite`; bank `loans` rows whose `farm_id` is the farm's extracted id | `ground_truth.json`, other farms' bank rows, company register, sanctions list |
| Evaluation | `packs.sqlite`, `findings.json`, `ground_truth.json` | nothing restricted |

- **Farm identity** is the `farm_id` (and `register_id`) in the application form's applicant table. It is never taken from a folder name or the truth file.
- Ingestion checks that every other document of the pack names the same `farm_id`. On a mismatch the pack is reported and not ingested.
- The pack folder name (`pack-07`) is a label, not an identity. Ingestion stores it in `packs` next to the validated `farm_id`. Commands 2 and 3 use it to label output, and command 3 joins on it with the ground truth in `packs/<pack>/`.

## Extracted record

Extraction returns a list of records per document, without interpretation:

```json
{"field": "parcel.hectares", "value": "30.10",
 "source": {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B5"}}
```

- `source` uses the ground-truth locator format: `page`, `table`, `row`, `column` for PDFs and `sheet`, `cell` for Excel. Table names and column ids are the ones in [synthetic data](synthetic-data.md#ground-truth-schema).
- Values keep their written form:
  - hectares: two-decimal strings;
  - money and counts: integers;
  - ids and names: strings.
- Totals are extracted as written, never recomputed.
- Extraction follows the layout (headers, data rows until the Total row, tables by heading text), not fixed cells or table indexes.
- Columns are found by their header, in any order. Other words for a known heading, column or label are listed in `src/agri_credit/extraction/labels.py`. A document with a heading that is not listed is rejected, never guessed.
- A PDF table that continues on a later page keeps one row numbering: `row` counts data rows across pages, and `page` is the page the cell is on.

## SQLite schema

`packs.sqlite` holds two layers.

- **Raw extraction output:** `extracted_records` keeps every record each extractor returned, in output order, before validation. `rejections` keeps what validation refused. Command 3 scores extraction from these tables only, so validation cannot change the measured score.
- **Curated rows for the rules:** entity tables hold the validated values; `value_sources` holds one row per stored value with its source. Command 2 reads only this layer, plus the rejected declared loan ids that tell it the declarations are incomplete.

| Table | Columns | Key |
|---|---|---|
| `extracted_records` | `pack`, `seq` (output order within the pack, from 1), `file`, `locator` (JSON, sorted keys), `field`, `raw_value` (JSON, as extracted) | `pack`, `seq` |
| `rejections` | `pack`, `seq` (the rejected record, or null when the whole pack is rejected), `reason` | none; ordered by `pack`, `seq` |
| `packs` | `pack`, `farm_id` (from the application form) | `pack`; `farm_id` unique |
| `farms` | `farm_id`, `register_id`, `business_name`, `requested_amount_eur`, `stated_hectares`, `stated_animals` | `farm_id` |
| `documents` | `farm_id`, `file`, `stated_farm_id`, `business_name` | `farm_id`, `file` |
| `parcels` | `parcel_id`, `farm_id`, `hectares`, `crop` | `parcel_id` |
| `animals` | `farm_id`, `category`, `count` | `farm_id`, `category` |
| `permits` | `farm_id`, `max_animals` | `farm_id` |
| `machinery_items` | `farm_id`, `row`, `item`, `value_eur` | `farm_id`, `row` |
| `balance_sheets` | `farm_id`, `machinery_value_eur` | `farm_id` |
| `declared_loans` | `loan_id`, `farm_id`, `principal_eur` | `loan_id` |
| `totals` | `farm_id`, `name` (`parcel_list.total_hectares`, `animal_register.total_animals`, `machinery_list.total_eur`), `value` | `farm_id`, `name` |
| `value_sources` | `entity` (table), `entity_key` (JSON list of the entity's key values), `field` (column), `farm_id`, `file`, `locator` (JSON, sorted keys) | `entity`, `entity_key`, `field` |

- Relationships: farm → parcel → crop, farm → permit, farm → animal category, farm → machinery item, farm → declared loan. All link through `farm_id`. The barn chain (farm → barn → pen → animal place) comes with the barn drawing in M6.
- Hectares are stored as two-decimal text, so they are compared as exact decimals.
- **Validation before insert:**
  - types;
  - two-decimal hectares;
  - non-negative counts and amounts;
  - one `farm_id` per pack.

  A rejected value is written to `rejections` with its record and kept out of the curated tables. A curated row whose key value was rejected is left out, and its other records are rejected with that reason. A rejected pack (for example a farm id mismatch) gets one `rejections` row with null `seq` and no `packs` row. Its extracted records are still stored and scored. Nothing is dropped silently.
- Ingesting the same set into a fresh file gives identical rows, raw and curated.
- Joins: `packs.farm_id` links a pack label to the curated tables; `extracted_records.pack` and `rejections.pack` use the same label.

## Findings

The rule checks apply the [inconsistency catalogue](synthetic-data.md#inconsistency-catalogue-m2) to written values, with its tolerances and boundary rule. `findings.json` holds the findings, sorted by pack and type:

```json
{"pack": "pack-07", "farm_id": "F-007", "type": "hectares",
 "values": ["60.00", "52.30"], "difference": "7.70", "tolerance": "0.50",
 "sources": [
   {"file": "application_form.pdf", "page": 1, "table": "summary", "row": 2, "column": "value"},
   {"file": "parcel_list.xlsx", "sheet": "Parcels", "cell": "B8"}]}
```

`values`, `difference` and `tolerance` follow the `planted` conventions of the synthetic data. Bank sources use the SQLite locator (`table`, `key`, `column`).
- `findings.json` is a JSON list. An `undisclosed_loan` finding lists every missing bank loan id in `values`, with one bank source each and the form's declared-loans table as the last source.
- A check runs only when both its values are in the curated tables. A value that was rejected or not extracted gives no finding for that check.
- `undisclosed_loan` runs only when no declared loan id of the pack was rejected (from `rejections` joined with `extracted_records`): the stored declarations are then complete. A valid empty declared-loans table is complete.

## Scoring: extraction

- **Expected set:** the pack's `stated` entries whose source file is a PDF or Excel file. Bank, register and sanctions entries are excluded.
- **Scored output:** the pack's `extracted_records` in `seq` order, including records that validation later rejected and packs that were rejected.
- **Match:** an extracted record matches an expected entry when file and locator are equal. Values are compared after decoding `raw_value`.

Each expected entry gets exactly one outcome:

| Outcome | Meaning |
|---|---|
| `correct` | a record with its locator, equal value |
| `wrong_value` | a record with its locator, different value |
| `missed` | no record with its locator |

Output that is not an expected outcome is counted separately:

| Count | Meaning |
|---|---|
| `unmatched` | a record whose locator is not in the expected set |
| `duplicate` | each record beyond the first for the same locator; the first in output order is scored |

Reported per document type and in total:
- the five counts;
- the number of rejected records and rejected packs, from `rejections`, listed with their reasons. They do not change the five counts;
- coverage = (`correct` + `wrong_value`) / expected;
- value accuracy = `correct` / expected.

## Scoring: findings

- **True positive:** a finding whose `(pack, type)` equals a planted `finding`. At most one finding per `(pack, type)` is scored.
- **Recall per type:** true positives / planted findings of that type.
- **Duplicate:** each further finding with the same `(pack, type)` as an earlier one. Counted separately, never as a false alarm.
- **False alarm:** any other finding, reported:
  - per pack;
  - with one subset: findings whose `(pack, type)` equals a planted `near_miss`. The subset is part of the total and is not added to it;
  - for clean packs and packs with findings separately.
- **Source correctness:** the share of true positives whose source set equals the expected evidence. Order is ignored.
  - `hectares`, `machinery`, `animal_count`, `permit`: the locators of the two `compared` stated keys.
  - `undisclosed_loan`: the bank row (`bank_records.sqlite`, table `loans`, key = loan id, column `loan_id`) plus the form's declared-loans table (`application_form.pdf`, page 1, table `declared_loans`, no row or column).
- **Value mismatches:** the number of true positives whose `values` or `difference` differ from `planted`.

## Reporting rules

- Numbers are reported as computed, with the commands and seed that produced them.
- A ratio with a zero denominator is undefined: `null` in JSON, "undefined" in Markdown, never 0 or 100 %.
- The documents come from one template per type. A high extraction score says nothing about other layouts, and the report states this.

## Other document layouts

The same 200 packs in each [template](synthetic-data.md#templates), seed 42: 10,896 values and 360 planted findings per template ([reports](https://github.com/miraccanince/agri-credit-assistant/pull/86)).

| Template | Values correct, before the change | After | Findings found, after |
|---|---|---|---|
| standard | 10,896 | 10,896 | 360 |
| relabelled | 0 | 10,896 | 360 |
| reordered | 0 | 10,896 | 360 |
| two-pages | 10,896 | 10,896 | 360 |

- Before the change the two failing templates were rejected as a whole. No wrong value was read.
- No false alarm in any run.
- The other words were added with the template in view, so the relabelled result shows that one list entry per word is enough. It does not show that documents with words nobody listed can be read: those are rejected.
