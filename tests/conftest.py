import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def tmp_src(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    return src


@pytest.fixture
def tmp_dst(tmp_path: Path) -> Path:
    """Return a destination path; does NOT auto-create the directory.

    Tests that exercise the "no destination yet" code path rely on this.
    """
    dst = tmp_path / "dst"
    return dst
