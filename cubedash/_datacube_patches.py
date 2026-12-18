"""
Performance workarounds for datacube-core.

``datacube.utils.documents.DocReader.__getattr__`` (used by ``Dataset.metadata``)
builds the dictionary of *every* system and search field of a dataset document,
twice, to return a single attribute. ``Dataset.id``, ``Dataset.center_time``,
``Dataset.time`` and the STAC conversion all hit it repeatedly, per dataset, so it
dominated request time on dataset, search and STAC pages.

This replaces ``__getattr__`` with a lazy lookup that extracts only the requested
field and returns exactly the same values. It should be removed once datacube-core
contains an equivalent fix.
"""

from __future__ import annotations

from datacube.utils.documents import DocReader, get_doc_offset

_PATCHED_MARKER = "_cubedash_lazy_getattr"


_MISSING = object()


def get_field(reader: DocReader, name: str, default=None):
    """
    Get a single field value from a DocReader (eg. ``dataset.metadata``), or ``default``.

    The same as ``reader.fields.get(name, default)`` but extracts only the one field
    instead of all of them (and so is safe for any field name, including those that
    clash with DocReader's own attributes, like "doc").
    """
    d = reader.__dict__
    offset = d["_system_offsets"].get(name)
    if offset is not None:
        return get_doc_offset(offset, d["_doc"])

    field = d["_search_fields"].get(name)
    if field is not None and field.can_extract:
        return field.extract(d["_doc"])
    return default


def _lazy_getattr(self: DocReader, name: str):
    # Same results as `self.fields[name]` (system fields take priority over search
    # fields), without extracting every other field.
    if "_system_offsets" not in self.__dict__:
        # Not initialised yet (eg. mid-unpickle/copy). Behave like a normal missing attr.
        raise AttributeError(name)

    value = get_field(self, name, _MISSING)
    if value is _MISSING:
        raise AttributeError(
            f"Unknown field {name!r}. Expected one of {list(self.fields.keys())!r}"
        )
    return value


def apply_patches() -> None:
    """Install the workarounds (safe to call more than once)."""
    if getattr(DocReader, _PATCHED_MARKER, False):
        return
    DocReader.__getattr__ = _lazy_getattr  # type: ignore[method-assign]
    setattr(DocReader, _PATCHED_MARKER, True)
