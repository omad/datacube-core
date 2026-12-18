"""
With caching enabled, cached page fragments (product menus) must still be correct
for each page they're shown on.
"""

from __future__ import annotations

import re

import pytest

from cubedash import _model, _pages

TYPE_CHECKING = False
if TYPE_CHECKING:
    from flask.testing import FlaskClient

METADATA_TYPES = ["metadata/eo3_landsat_ard.odc-type.yaml"]
PRODUCTS = ["products/ga_ls8c_ard_3.odc-product.yaml"]
DATASETS = ["datasets/ga_ls8c_ard_3-sample.yaml"]

pytestmark = pytest.mark.usefixtures("auto_odc_db")


@pytest.fixture()
def cached_client(client: FlaskClient) -> FlaskClient:
    app = client.application
    app.config.update({"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300})
    _model.cache.init_app(app, config=app.config)
    _model.cache.clear()
    _pages._GROUPED_PRODUCTS_MEMO.clear()
    yield client
    _model.cache.clear()
    _pages._GROUPED_PRODUCTS_MEMO.clear()
    app.config["CACHE_TYPE"] = "NullCache"
    _model.cache.init_app(app, config=app.config)


def _menu_html(html: str) -> str:
    start = html.index('<div class="option-menu">')
    return html[start : html.index('<div class="footer">', start)]


def _menu_links(html: str) -> list[str]:
    return re.findall(r'href="([^"]+)"\s+title="[^"]*"\s+class="option-menu-link', html)


@pytest.mark.parametrize("env_name", ("default",), indirect=True)
def test_cached_menus_match_each_page(cached_client: FlaskClient) -> None:
    def get(url: str) -> str:
        rv = cached_client.get(url)
        assert rv.status_code == 200, url
        return rv.text

    product_page = get("/products/ga_ls8c_ard_3")
    assert _menu_links(product_page) == ["/products/ga_ls8c_ard_3"]
    # Second (cached) render has an identical menu.
    assert _menu_html(get("/products/ga_ls8c_ard_3")) == _menu_html(product_page)

    # A different page type must link to its own endpoint, not the cached one.
    assert _menu_links(get("/products/ga_ls8c_ard_3/datasets")) == [
        "/products/ga_ls8c_ard_3/datasets"
    ]

    # The global "Products" menu is on every page.
    for url in ("/products", "/products/ga_ls8c_ard_3/datasets", "/about"):
        assert 'class="datacube-product-name" href="/products/ga_ls8c_ard_3"' in get(
            url
        ), url

    # A subpath deployment mustn't reuse the root deployment's cached links.
    rv = cached_client.get(
        "/products/ga_ls8c_ard_3", environ_overrides={"SCRIPT_NAME": "/explorer"}
    )
    assert rv.status_code == 200
    assert _menu_links(rv.text) == ["/explorer/products/ga_ls8c_ard_3"]
    assert 'href="/explorer/products/ga_ls8c_ard_3">ga_ls8c_ard_3</a>' in rv.text
