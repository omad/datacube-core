"""
Repeatable endpoint timing benchmark (not part of the normal test run).

    uv run pytest integration_tests/bench_endpoints.py -s -p no:cacheprovider

Environment variables:
    BENCH_N        requests per URL (default 30)
    BENCH_PROFILE  if set, write cProfile stats per URL into this directory
    BENCH_CACHE    "file" (default, like production) or "null"
    BENCH_EXTRA_PRODUCTS  add this many cloned (empty) products, to simulate an
                   index with many products (default 0)
"""

from __future__ import annotations

import cProfile
import os
import statistics
import tempfile
import time
from pathlib import Path

import pytest

from cubedash import _model

# Reuse the STAC test data: many metadata types/products, like a real deployment.
from integration_tests.test_stac import (  # noqa: F401
    DATASETS,
    METADATA_TYPES,
    PRODUCTS,
)

pytestmark = pytest.mark.usefixtures("auto_odc_db")

N = int(os.environ.get("BENCH_N", "30"))


def _urls() -> list[tuple[str, str]]:
    store = _model.STORE
    ds_id = None
    product = "ga_ls8c_ard_3"
    for ds in store.index.datasets.search(product=product, limit=1):
        ds_id = ds.id
    assert ds_id, "no sample dataset"
    return [
        ("home", "/"),
        ("products", "/products"),
        ("product", f"/products/{product}"),
        ("product-year", f"/products/{product}/2022"),
        ("datasets-search", f"/products/{product}/datasets"),
        ("dataset-page", f"/products/{product}/datasets/{ds_id}"),
        ("dataset-yaml", f"/dataset/{ds_id}.odc-metadata.yaml"),
        ("stac-root", "/stac"),
        ("stac-collection", f"/stac/collections/{product}"),
        ("stac-item", f"/stac/collections/{product}/items/{ds_id}"),
        ("stac-search", f"/stac/search?collection={product}&limit=10"),
        ("api-datasets", f"/api/datasets/{product}"),
    ]


def _analyze() -> None:
    """Refresh planner statistics, as autovacuum would on a real database."""
    from sqlalchemy import text

    with _model.STORE.index._db._engine.connect() as conn:
        conn.execute(text("COMMIT"))
        conn.execute(text("ANALYZE"))


def _add_extra_products(count: int) -> None:
    """Clone an existing product definition under new names."""
    store = _model.STORE
    template = store.get_product("ga_ls8c_ard_3").definition
    for i in range(count):
        definition = {
            **template,
            "name": f"bench_clone_{i:04d}",
            "metadata_type": template["metadata_type"],
        }
        store.index.products.add_document(definition)
    _analyze()
    # Forget the cached product lists.
    store.all_products.cache_clear()
    store.get_product.cache_clear()
    store._product_by_id.cache_clear()
    _model.cache.clear()


@pytest.mark.parametrize("env_name", ("default",), indirect=True)
def test_bench(client) -> None:
    app = client.application
    app.debug = bool(os.environ.get("BENCH_DEBUG"))
    if extra := int(os.environ.get("BENCH_EXTRA_PRODUCTS", "0")):
        _add_extra_products(extra)
    else:
        _analyze()
    if os.environ.get("BENCH_CACHE", "file") == "file":
        cache_dir = tempfile.mkdtemp(prefix="explorer-bench-cache-")
        # Configured the same way as a deployment's settings file would.
        app.config.update(
            {
                "CACHE_TYPE": "FileSystemCache",
                "CACHE_DIR": cache_dir,
                "CACHE_DEFAULT_TIMEOUT": 300,
            }
        )
        _model.cache.init_app(app, config=app.config)
    prof_dir = os.environ.get("BENCH_PROFILE")
    if prof_dir:
        Path(prof_dir).mkdir(parents=True, exist_ok=True)

    print(f"\n{'name':18} {'status':>6} {'min ms':>8} {'median ms':>10} {'mean ms':>8}")
    for name, url in _urls():
        rv = client.get(url, follow_redirects=True)  # warm-up (fills caches)
        status = rv.status_code
        times = []
        pr = cProfile.Profile() if prof_dir else None
        for _ in range(N):
            t = time.perf_counter()
            if pr:
                pr.enable()
            client.get(url, follow_redirects=True)
            if pr:
                pr.disable()
            times.append((time.perf_counter() - t) * 1000)
        if pr:
            pr.dump_stats(str(Path(prof_dir) / f"{name}.pstats"))
        print(
            f"{name:18} {status:>6} {min(times):8.1f} "
            f"{statistics.median(times):10.1f} {statistics.mean(times):8.1f}"
        )
