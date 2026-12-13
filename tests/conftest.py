import shutil

import pytest

from agri_credit.synthetic.packs import GROUND_TRUTH, write_set


@pytest.fixture(scope="session")
def sets(tmp_path_factory):
    """The seed 42 set, and a copy of it without any ground truth file."""
    original = write_set(42, tmp_path_factory.mktemp("out"))
    blind = tmp_path_factory.mktemp("blind") / "set"
    shutil.copytree(original, blind)
    for truth in blind.rglob(GROUND_TRUTH):
        truth.unlink()
    return original, blind
