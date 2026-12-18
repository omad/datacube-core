"""
The lazy DocReader lookup must return exactly what the full `.fields` mapping does.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from datacube.model import MetadataType
from datacube.utils import read_documents

from cubedash._datacube_patches import apply_patches, get_field

DATA = Path(__file__).parent / "data"


def _reader():
    [(_, md_doc)] = read_documents(DATA / "metadata/eo3_landsat_ard.odc-type.yaml")
    [(_, ds_doc), *_] = read_documents(DATA / "datasets/ga_ls8c_ard_3-sample.yaml")
    return MetadataType(md_doc).dataset_reader(ds_doc)


def test_lazy_getattr_matches_fields() -> None:
    apply_patches()
    apply_patches()  # idempotent
    reader = _reader()
    fields = reader.fields
    assert len(fields) > 10
    for name, value in fields.items():
        assert getattr(reader, name) == value, name
        assert get_field(reader, name, "default") == value, name


def test_unknown_field() -> None:
    reader = _reader()
    with pytest.raises(AttributeError, match="Unknown field 'nope'"):
        _ = reader.nope
    assert get_field(reader, "nope") is None
    assert get_field(reader, "nope", 5) == 5
    # Names that clash with DocReader's own attributes aren't fields.
    assert get_field(reader, "doc", "missing") == "missing"
    assert not hasattr(reader, "nope")


def test_copy_does_not_recurse() -> None:
    import copy

    reader = _reader()
    assert copy.deepcopy(reader).id == reader.id
