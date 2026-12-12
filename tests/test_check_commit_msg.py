import pytest
from check_commit_msg import main


@pytest.fixture
def deny_list(tmp_path):
    path = tmp_path / "deny-names.txt"
    path.write_text("# placeholder names\nExampleBot\n\nSample Assistant\n", encoding="utf-8")
    return path


def check(tmp_path, message, *extra):
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text(message, encoding="utf-8")
    return main(["check_commit_msg.py", str(path), *map(str, extra)])


def test_clean_message_passes(tmp_path, deny_list, capsys):
    assert check(tmp_path, "Add the parcel extractor.\n", deny_list) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("trailer", ["Co-Authored-By: A <a@x>", "co-authored-by:B <b@x>"])
def test_any_co_author_trailer_is_rejected(tmp_path, deny_list, capsys, trailer):
    assert check(tmp_path, f"Add tests.\n\n{trailer}\n", deny_list) == 1
    assert "Co-Authored-By trailer" in capsys.readouterr().err


@pytest.mark.parametrize(
    "line", ["Generated with some tool", "- generated with x", "* GENERATED WITH y"]
)
def test_generated_with_line_is_rejected(tmp_path, deny_list, capsys, line):
    assert check(tmp_path, f"Add tests.\n\n{line}\n", deny_list) == 1
    assert "'Generated with' line" in capsys.readouterr().err


def test_generated_with_inside_a_sentence_passes(tmp_path, deny_list):
    assert check(tmp_path, "Add packs generated with a fixed seed.\n", deny_list) == 0


@pytest.mark.parametrize(
    "message",
    ["Fix bug found by examplebot.\n", "Fix bug.\n\nReviewed with SAMPLE  ASSISTANT.\n"],
)
def test_listed_name_is_rejected_case_insensitive(tmp_path, deny_list, capsys, message):
    assert check(tmp_path, message, deny_list) == 1
    assert "denied name" in capsys.readouterr().err


def test_name_inside_a_longer_word_passes(tmp_path, deny_list):
    assert check(tmp_path, "Rename ExampleBots table.\n", deny_list) == 0


@pytest.mark.parametrize(
    "message",
    [
        "Add tests.\n\n# Generated with ExampleBot\n",
        "Add tests.\n# ------------------------ >8 ------------------------\nCo-Authored-By: A\n",
        "Add tests.\n# reviewed by ExampleBot\n",
    ],
)
def test_comment_and_scissors_lines_are_checked(tmp_path, deny_list, message):
    # With -m or -F, git's default cleanup keeps these lines in the commit.
    assert check(tmp_path, message, deny_list) == 1


def test_missing_deny_list_warns_and_still_rejects_trailers(tmp_path, capsys):
    missing = tmp_path / "absent.txt"

    assert check(tmp_path, "Fix bug found by ExampleBot.\n", missing) == 0
    assert "names are not checked" in capsys.readouterr().err

    assert check(tmp_path, "Add tests.\n\nCo-Authored-By: A <a@x>\n", missing) == 1
    assert check(tmp_path, "Add tests.\n\nGenerated with a tool\n", missing) == 1
    assert "names are not checked" in capsys.readouterr().err
