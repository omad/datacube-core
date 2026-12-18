"""
SummaryStore.get_item(): looking up a single dataset by id.

It must give the same result as the general search, but without the cost of one.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import event

from cubedash.summary._stores import ItemSort

# Products with and without eo3, with different crses/footprints/regions.
from integration_tests.test_stac import DATASETS, METADATA_TYPES, PRODUCTS  # noqa: F401

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from flask.testing import FlaskClient

    from cubedash.summary import SummaryStore
    from cubedash.summary._stores import DatasetItem

pytestmark = pytest.mark.usefixtures("auto_odc_db")

# How many datasets of each product to compare
SAMPLE_PER_PRODUCT = 5


@contextmanager
def count_statements(store: SummaryStore) -> Iterator[list[str]]:
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(store.e_index.engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(store.e_index.engine, "before_cursor_execute", record)


def _comparable(item: DatasetItem | None):
    """Everything about an item, in a form that can be compared."""
    assert item is not None
    return (
        item.as_geojson(),
        item.geometry.wkt if item.geometry is not None else None,
        str(item.geometry.crs) if item.geometry is not None else None,
        item.odc_dataset.id if item.odc_dataset is not None else None,
        item.odc_dataset.metadata_doc if item.odc_dataset is not None else None,
    )


def _search_one(store: SummaryStore, dataset_id: uuid.UUID, **kwargs):
    [item] = store.search_items(
        dataset_ids=[dataset_id], order=ItemSort.UNSORTED, **kwargs
    )
    return item


def _sample_ids(store: SummaryStore) -> list[uuid.UUID]:
    ids = []
    for product in store.all_products():
        ids.extend(
            ds.id
            for ds in store.index.datasets.search(
                product=product.name, limit=SAMPLE_PER_PRODUCT
            )
        )
    return ids


@pytest.mark.parametrize("env_name", ("default",), indirect=True)
@pytest.mark.parametrize("full_dataset", [True, False])
def test_get_item_matches_search(
    client: FlaskClient, summary_store: SummaryStore, full_dataset: bool
) -> None:
    ids = _sample_ids(summary_store)
    assert len(ids) > 10, "Expected to compare datasets from many products"

    for dataset_id in ids:
        expected = _search_one(summary_store, dataset_id, full_dataset=full_dataset)
        actual = summary_store.get_item(dataset_id, full_dataset=full_dataset)
        assert _comparable(actual) == _comparable(expected), dataset_id
        assert (actual.odc_dataset is not None) == full_dataset


@pytest.mark.parametrize("env_name", ("default",), indirect=True)
def test_get_item_unknown_id(client: FlaskClient, summary_store: SummaryStore) -> None:
    assert summary_store.get_item(uuid.uuid4()) is None
    assert summary_store.get_item(uuid.uuid4(), full_dataset=False) is None


@pytest.mark.parametrize("env_name", ("default",), indirect=True)
def test_get_item_is_a_cheap_lookup(
    client: FlaskClient, summary_store: SummaryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    [dataset_id, *_] = _sample_ids(summary_store)
    summary_store.get_item(dataset_id)  # (warm any caches)

    def _no_search_machinery(*args, **kwargs):
        raise AssertionError("get_item() shouldn't build the search field expressions")

    monkeypatch.setattr(summary_store, "_get_field_exprs", _no_search_machinery)

    with count_statements(summary_store) as statements:
        assert summary_store.get_item(dataset_id) is not None

    # One for the spatial summary row, one for the full ODC dataset.
    assert len(statements) == 2, statements
    # And nothing that scales with the number of products: no joins to the dataset
    # table, no subqueries for every field of every product's metadata type.
    spatial_query = next(s for s in statements if "dataset_spatial" in s)
    assert " JOIN " not in spatial_query.upper()


# Keep this last: it removes a dataset from the database.
@pytest.mark.parametrize("env_name", ("default",), indirect=True)
def test_get_item_dataset_removed_from_odc(
    client: FlaskClient, summary_store: SummaryStore
) -> None:
    """
    A summary row can outlive its dataset until the summaries are next refreshed.
    A full item can't be built for it, so (as in search) it's not found.
    """
    # Something that isn't the source of other datasets, so that it can be deleted.
    dataset_id = next(
        i
        for i in _sample_ids(summary_store)
        if not list(summary_store.e_index.get_datasets_derived(i, limit=1)[0])
    )
    summary_store.index.datasets.archive([dataset_id])
    summary_store.index.datasets.purge([dataset_id])

    assert summary_store.get_item(dataset_id) is None
    assert (
        list(summary_store.search_items(dataset_ids=[dataset_id], full_dataset=True))
        == []
    )
    # The summary information is still there.
    assert summary_store.get_item(dataset_id, full_dataset=False) is not None
