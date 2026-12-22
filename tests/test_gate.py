from pathlib import Path

import pytest

from scripts.coverage_gate import totals


def test_missing():
    with pytest.raises(KeyError):
        totals({"files": {}}, {})


def test_empty_and_omissions():
    ui = {str(p): {"lines": {"covered": 0, "total": 0}} for p in Path("web/src").glob("*.ts*")}
    py = {
        "files": {
            str(p): {"summary": {"covered_lines": 0, "num_statements": 0}}
            for p in Path("src/lecturemind").glob("*.py")
        }
    }
    with pytest.raises(ValueError):
        totals(py, ui)
    py["files"].pop("src/lecturemind/domain.py")
    with pytest.raises(KeyError):
        totals(py, ui)
