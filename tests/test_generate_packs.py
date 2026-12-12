from generate_packs import main


def files(folder):
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def test_two_runs_with_the_same_seed_write_identical_files(tmp_path):
    first = main(["--seed", "42", "--out", str(tmp_path / "first")])
    second = main(["--seed", "42", "--out", str(tmp_path / "second")])

    assert first.name == second.name == "seed-42"
    written = files(first)
    assert {name.rsplit(".", 1)[1] for name in written} == {"pdf", "xlsx", "sqlite", "csv", "json"}
    assert len([name for name in written if name.endswith("ground_truth.json")]) == 20
    assert written == files(second)
