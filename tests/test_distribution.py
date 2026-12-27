"""Reject an unapproved artifact even if the package inventory otherwise matches."""

import zipfile

import pytest

from tools import verify_distribution as verify


def test_prohibited_wheel_member(tmp_path):
    archive = tmp_path / "probe.whl"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("vol_trading_strats/observations.parquet", b"deliberately empty test file")
    with pytest.raises(ValueError, match="observations.parquet"):
        verify.check_wheel(archive, verify.read_inventory())


def test_modified_code_rejected():
    with pytest.raises(ValueError, match="Changed contents"):
        verify.match({"module.py": b"changed"}, {"module.py": verify.sha(b"expected")})


def test_metadata_held():
    assert verify.PROJECT["version"].endswith("+private")
    assert "Private :: Do Not Upload" in verify.PROJECT["classifiers"]
    assert "urls" not in verify.PROJECT
    assert verify.PROJECT["license"] == "MIT"


@pytest.mark.parametrize("header", [b"", b"License-Expression: GPL-3.0-only\n",
                                    b"License-Expression: MIT\nLicense-Expression: MIT\n"])
def test_require_single_mit_expression(header: bytes) -> None:
    with pytest.raises(ValueError, match="Expected one MIT licence expression"):
        verify.check_metadata(header + b"\n")
