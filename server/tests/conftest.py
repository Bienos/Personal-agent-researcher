"""Test configuration: an isolated database per test session, no network, no model keys."""
import os
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="dos-test-")
os.environ["DOS_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ["DOS_RAW_DIR"] = str(Path(_TMP) / "raw")
os.environ["DOS_DODDY_REPO"] = str(Path(_TMP) / "no-repo")
for k in ("ANTHROPIC_API_KEY", "EXA_API_KEY", "DOS_GITHUB_TOKEN", "DOS_API_TOKEN", "DOS_INPROCESS_WORKER"):
    os.environ.pop(k, None)

import pytest  # noqa: E402

from doddy_os import db as dbm  # noqa: E402
from doddy_os.connectors import paeval  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "paeval"


@pytest.fixture()
def conn(tmp_path):
    c = dbm.connect(tmp_path / "unit.db")
    yield c
    c.close()


@pytest.fixture(scope="session")
def seeded_path():
    """The session database, seeded once from the fixture exports."""
    c = dbm.connect(os.environ["DOS_DB_PATH"])
    paeval.ingest(c, local_dir=str(FIXTURES))
    c.close()
    return os.environ["DOS_DB_PATH"]


@pytest.fixture()
def seeded(seeded_path):
    c = dbm.connect(seeded_path)
    yield c
    c.close()
