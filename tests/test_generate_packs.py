import json

import pytest
from generate_packs import main


def files(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def test_two_runs_with_the_same_seed_write_identical_files(tmp_path):
    first = main(["--count", "20", "--out", str(tmp_path / "first")])
    second = main(["--count", "20", "--out", str(tmp_path / "second")])

    assert first.name == second.name == "seed-42"
    written = files(first)
    assert {name.rsplit(".", 1)[1] for name in written} == {"pdf", "xlsx", "sqlite", "csv", "json"}
    assert len([name for name in written if name.endswith("ground_truth.json")]) == 20
    assert written == files(second)


def test_a_smaller_set_is_the_start_of_a_larger_one_and_replaces_it(tmp_path):
    folder = main(["--count", "40", "--out", str(tmp_path)])
    larger = files(folder)
    assert main(["--count", "20", "--out", str(tmp_path)]) == folder
    smaller = files(folder)

    assert len({name.split("/")[1] for name in smaller if name.startswith("packs/")}) == 20
    for name, content in smaller.items():
        if name.endswith((".pdf", ".xlsx")):
            assert content == larger[name], name
        elif name.endswith("ground_truth.json"):
            few, many = json.loads(content), json.loads(larger[name])
            assert (few["facts"], few["planted"]) == (many["facts"], many["planted"]), name


@pytest.mark.parametrize("count", ["0", "30", "-20"])
def test_a_count_that_is_not_a_number_of_blocks_is_refused(tmp_path, count):
    with pytest.raises(SystemExit):
        main(["--count", count, "--out", str(tmp_path)])
    assert not list(tmp_path.iterdir())
