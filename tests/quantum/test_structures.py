import hashlib

import pytest

from qstudio_quantum.structures import parse_structure


def test_structure_snapshot_has_original_hash_and_coordinates():
    raw = b"2\nRecorded geometry\nH 0 0 0\nH 0.735 0 0\n"
    value = parse_structure("structures/h2.xyz", raw)
    assert value["sha256"] == hashlib.sha256(raw).hexdigest()
    assert value["atoms"][1] == {"element": "H", "xyz": [0.735, 0, 0]}
    assert value["unit"] == "angstrom"


@pytest.mark.parametrize("raw", [
    b"2\nTruncated\nH 0 0 0\n",
    b"1\nInvalid element\nXx 0 0 0\n",
    b"1\nInfinite coordinate\nH inf 0 0\n",
    b"1\nNot a number\nH x 0 0\n",
    b"1\nUnbounded\nH 1000001 0 0\n",
    b"257\nToo many atoms\n",
    b"\xff",
    b"x" * 64001,
])
def test_rejects_invalid_coordinates(raw):
    with pytest.raises(ValueError):
        parse_structure("bad.xyz", raw)


def test_smiles_is_inert_bounded_text():
    assert parse_structure("ethanol.smi", b"CCO\n")["smiles"] == "CCO"
    for value in (b"<script>alert(1)</script>", b"CCO\nCCC", b"C" * 513):
        with pytest.raises(ValueError):
            parse_structure("bad.smi", value)
