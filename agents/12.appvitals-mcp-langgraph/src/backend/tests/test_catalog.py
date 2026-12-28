"""The catalog: each message, and which application a record belongs to."""

import pytest
import yaml
from appvitals.catalog import CatalogError, find_app, load_catalog
from appvitals.config import DATA_DIR


def entry(app_id="checkout", **source_ids):
    """A catalog entry whose IDs start with the ID of the application."""
    ids = {source: [f"{app_id}-{source}"] for source in ("icm", "slo", "ado", "s360", "governance", "web")}
    return {
        "id": app_id,
        "name": app_id.title(),
        "organization": "Commerce",
        "team": "A Team",
        "tier": 1,
        "source_ids": {**ids, **source_ids},
    }


def load(tmp_path, *entries):
    file = tmp_path / "catalog.yaml"
    file.write_text(yaml.safe_dump(list(entries)))
    return load_catalog(file)


def error_of(tmp_path, *entries):
    with pytest.raises(CatalogError) as caught:
        load(tmp_path, *entries)
    return str(caught.value)


def test_real_catalog():
    apps = load_catalog(DATA_DIR / "catalog.yaml")
    organizations = [app.organization for app in apps.values()]
    assert len(apps) == 42
    assert len(set(organizations)) == 6
    assert all(organizations.count(name) == 7 for name in set(organizations))
    assert sum(app.source_ids["web"] is None for app in apps.values()) == 6
    assert sum(app.source_ids["slo"] is None for app in apps.values()) == 4


@pytest.mark.parametrize("field", ["name", "organization", "team", "tier", "source_ids"])
def test_missing_field(tmp_path, field):
    broken = entry()
    del broken[field]
    assert error_of(tmp_path, broken) == f"The catalog is wrong: checkout: {field} is missing."


@pytest.mark.parametrize("value", [None, [], [""], "checkout-oncall"])
def test_source_without_ids(tmp_path, value):
    assert error_of(tmp_path, entry(icm=value)) == "The catalog is wrong: checkout: icm is missing."


@pytest.mark.parametrize("app_id", [None, "Check Out", "a/b"])
def test_unusable_id(tmp_path, app_id):
    broken = {**entry(), "id": app_id}
    assert error_of(tmp_path, entry("search"), broken) == "The catalog is wrong: entry 2: id is missing."


def test_double_id_ignores_case(tmp_path):
    message = error_of(tmp_path, entry(icm=["Team-A"]), entry("search", icm=["team-a"]))
    assert message == 'The catalog is wrong: the icm ID "team-a" belongs to checkout and search.'


def test_double_application(tmp_path):
    assert 'the application ID "checkout" belongs to' in error_of(tmp_path, entry(), entry())


def test_same_id_in_two_sources_is_fine(tmp_path):
    assert len(load(tmp_path, entry(icm=["x"], web=["x"]))) == 1


def test_none(tmp_path):
    app = load(tmp_path, entry(slo="none", web="none"))["checkout"]
    assert app.source_ids["slo"] is None
    assert app.source_ids["web"] is None
    message = 'The catalog is wrong: checkout: "none" is allowed only for slo and web.'
    assert error_of(tmp_path, entry(icm="none")) == message


def test_another_source(tmp_path):
    apps = load(tmp_path, entry(helpdesk=["desk-1"]), entry("search"))
    assert find_app(apps, "helpdesk", "desk-1", "exact") == "checkout"
    assert find_app(apps, "helpdesk", "desk-2", "exact") is None


def test_find_exact(tmp_path):
    apps = load(tmp_path, entry(icm=["Team-A"]), entry("search"))
    assert find_app(apps, "icm", "TEAM-a", "exact") == "checkout"
    assert find_app(apps, "icm", "Team-A\\Below", "exact") is None


def test_find_path(tmp_path):
    apps = load(tmp_path, entry(ado=["Contoso\\Check"]), entry("search", ado=["Contoso\\Check\\Search"]))
    assert find_app(apps, "ado", "contoso\\check\\UI", "path") == "checkout"
    assert find_app(apps, "ado", "Contoso\\Check\\Search\\UI", "path") == "search"  # the longest one
    assert find_app(apps, "ado", "Contoso\\Checkout", "path") is None
    assert find_app(apps, "ado", "Contoso", "path") is None
