"""Unit tests for listener.geoip — routability filter, record parser, resolver layer.

No real MMDB file is required. The routability + parsing logic is tested
with synthetic inputs, and the resolver-substitution path is tested with
StubGeoIPResolver. End-to-end MMDB integration is a manual one-off check
documented in geoip.py's module docstring.

Run from the listener/ directory:
    pytest tests/test_geoip.py -v
"""
from __future__ import annotations

import pytest

from listener import geoip
from listener.geoip import (
    GeoIPResolver,
    GeoPoint,
    StubGeoIPResolver,
    _is_routable,
    _parse_record,
    lookup,
    set_default_resolver,
)


@pytest.fixture(autouse=True)
def _reset_resolver_each_test():
    """Every test gets a fresh module state. set_default_resolver clears
    the lru_cache too."""
    set_default_resolver(None)
    yield
    set_default_resolver(None)


# --------------------------------------------------------------------------
# _is_routable
# --------------------------------------------------------------------------


def test_routable_public_ipv4():
    assert _is_routable("8.8.8.8") is True
    assert _is_routable("1.1.1.1") is True
    assert _is_routable("81.2.69.142") is True  # in MaxMind test corpus


def test_routable_public_ipv6():
    # Cloudflare public DNS over IPv6
    assert _is_routable("2606:4700:4700::1111") is True


def test_not_routable_rfc1918_private():
    assert _is_routable("10.0.0.1") is False
    assert _is_routable("172.16.5.1") is False
    assert _is_routable("192.168.1.1") is False


def test_not_routable_loopback():
    assert _is_routable("127.0.0.1") is False
    assert _is_routable("::1") is False


def test_not_routable_link_local():
    assert _is_routable("169.254.1.1") is False
    assert _is_routable("fe80::1") is False


def test_not_routable_multicast_and_unspecified():
    assert _is_routable("224.0.0.1") is False
    assert _is_routable("0.0.0.0") is False


def test_not_routable_ipv6_ula():
    """fc00::/7 — IPv6 unique local addresses, the IPv6 equivalent of RFC1918."""
    assert _is_routable("fd12:3456:789a::1") is False


def test_not_routable_empty_or_garbage():
    assert _is_routable("") is False
    assert _is_routable("not.an.ip") is False
    assert _is_routable("999.999.999.999") is False
    assert _is_routable("hostname.example.com") is False


# --------------------------------------------------------------------------
# _parse_record — full / minimal / malformed MaxMind record shapes
# --------------------------------------------------------------------------


def test_parse_record_full_shape():
    """A typical GeoLite2-City record with all fields present."""
    record = {
        "city": {"geoname_id": 6940463, "names": {"en": "Frankfurt am Main"}},
        "country": {"iso_code": "DE", "names": {"en": "Germany"}},
        "location": {
            "latitude": 50.1153,
            "longitude": 8.6839,
            "time_zone": "Europe/Berlin",
        },
    }
    geo = _parse_record(record)
    assert geo is not None
    assert geo.lat == pytest.approx(50.1153)
    assert geo.lon == pytest.approx(8.6839)
    assert geo.country == "DE"
    assert geo.city == "Frankfurt am Main"


def test_parse_record_country_level_only_no_city():
    """Some IP ranges resolve to country but no city — still useful."""
    record = {
        "country": {"iso_code": "FI", "names": {"en": "Finland"}},
        "location": {"latitude": 64.0, "longitude": 26.0},
    }
    geo = _parse_record(record)
    assert geo is not None
    assert geo.country == "FI"
    assert geo.city is None


def test_parse_record_missing_location_returns_none():
    """No lat/lon means we can't place this peer — None is the right answer."""
    record = {"country": {"iso_code": "GB"}}
    assert _parse_record(record) is None


def test_parse_record_partial_location_returns_none():
    """Latitude without longitude is not enough."""
    record = {"location": {"latitude": 50.0}}
    assert _parse_record(record) is None


def test_parse_record_missing_country_iso_uses_empty_string():
    record = {
        "location": {"latitude": 1.0, "longitude": 2.0},
    }
    geo = _parse_record(record)
    assert geo is not None
    assert geo.country == ""


def test_parse_record_country_without_iso_code():
    """Defensive: country dict exists but has no iso_code."""
    record = {
        "country": {"names": {"en": "Unknown"}},
        "location": {"latitude": 1.0, "longitude": 2.0},
    }
    geo = _parse_record(record)
    assert geo is not None
    assert geo.country == ""


def test_parse_record_empty_dict_returns_none():
    assert _parse_record({}) is None


def test_parse_record_lat_lon_coerced_to_float():
    """MaxMind sometimes emits ints; we should still get a GeoPoint with floats."""
    record = {
        "country": {"iso_code": "FI"},
        "location": {"latitude": 60, "longitude": 25},  # ints
    }
    geo = _parse_record(record)
    assert geo is not None
    assert isinstance(geo.lat, float)
    assert isinstance(geo.lon, float)


# --------------------------------------------------------------------------
# StubGeoIPResolver — round-trip
# --------------------------------------------------------------------------


def test_stub_resolver_returns_set_geo():
    geo_fra = GeoPoint(50.11, 8.68, "DE", "Frankfurt")
    stub = StubGeoIPResolver({"81.2.69.142": geo_fra})
    assert stub.lookup("81.2.69.142") == geo_fra


def test_stub_resolver_returns_none_for_unknown():
    stub = StubGeoIPResolver({"81.2.69.142": GeoPoint(50.0, 8.0, "DE", None)})
    assert stub.lookup("8.8.8.8") is None


def test_stub_resolver_does_not_filter_routability():
    """The stub itself is dumb — routability is the public lookup()'s job."""
    geo = GeoPoint(50.0, 8.0, "DE", None)
    stub = StubGeoIPResolver({"127.0.0.1": geo})
    # The stub will happily return a result for a loopback IP — this is
    # the correct, dumb behavior. Only the public lookup() blocks it.
    assert stub.lookup("127.0.0.1") == geo


def test_stub_resolver_set_method():
    stub = StubGeoIPResolver()
    stub.set("8.8.8.8", GeoPoint(37.0, -122.0, "US", "Mountain View"))
    assert stub.lookup("8.8.8.8") is not None


# --------------------------------------------------------------------------
# Public lookup() — integration with set_default_resolver
# --------------------------------------------------------------------------


def test_public_lookup_via_stub_resolver():
    geo_fra = GeoPoint(50.11, 8.68, "DE", "Frankfurt")
    set_default_resolver(StubGeoIPResolver({"81.2.69.142": geo_fra}))
    assert lookup("81.2.69.142") == geo_fra


def test_public_lookup_filters_private_ips_before_resolver():
    """Even if the resolver has a result for 127.0.0.1 (it shouldn't,
    but in tests it might), the public lookup must short-circuit on
    routability and return None."""
    set_default_resolver(
        StubGeoIPResolver({"127.0.0.1": GeoPoint(0, 0, "XX", None)})
    )
    assert lookup("127.0.0.1") is None


def test_public_lookup_returns_none_for_unknown_ip():
    set_default_resolver(StubGeoIPResolver({}))
    assert lookup("8.8.8.8") is None


def test_public_lookup_is_cached():
    """Repeated calls for the same IP should hit the cache, not the resolver."""

    class CountingResolver:
        def __init__(self) -> None:
            self.calls = 0

        def lookup(self, ip):
            self.calls += 1
            return GeoPoint(50.0, 8.0, "DE", "Frankfurt")

    counter = CountingResolver()
    set_default_resolver(counter)
    lookup("8.8.8.8")
    lookup("8.8.8.8")
    lookup("8.8.8.8")
    assert counter.calls == 1


def test_set_default_resolver_clears_cache():
    """Switching resolvers must invalidate cached entries from the previous one."""

    set_default_resolver(StubGeoIPResolver({"8.8.8.8": GeoPoint(1, 2, "X", None)}))
    first = lookup("8.8.8.8")
    assert first is not None and first.country == "X"

    set_default_resolver(StubGeoIPResolver({"8.8.8.8": GeoPoint(3, 4, "Y", None)}))
    second = lookup("8.8.8.8")
    assert second is not None and second.country == "Y"


def test_set_default_resolver_to_none_resets():
    """Passing None means 'reconstruct from env on next call.' For this
    test we just verify it doesn't error and clears the cache."""
    set_default_resolver(StubGeoIPResolver({"8.8.8.8": GeoPoint(0, 0, "X", None)}))
    lookup("8.8.8.8")
    set_default_resolver(None)
    # Cache cleared — but next lookup will try to construct a real
    # GeoIPResolver from env. Since the default MMDB doesn't exist in the
    # test environment, the FIRST routable IP lookup would fail. We can't
    # easily test the failure without an env trick; the assertion here is
    # simply that the reset itself returns without raising.


# --------------------------------------------------------------------------
# GeoIPResolver — error paths (without an actual MMDB file)
# --------------------------------------------------------------------------


def test_real_resolver_raises_on_missing_mmdb_file_at_first_lookup(tmp_path):
    """Resolver construction is lazy — only the first lookup() opens the file
    and raises if it's missing. This lets ListenerContext construction succeed
    in tests / mock runs that never actually call lookup."""
    nonexistent = tmp_path / "does-not-exist.mmdb"
    resolver = GeoIPResolver(nonexistent)  # construction OK
    with pytest.raises(FileNotFoundError) as excinfo:
        resolver.lookup("8.8.8.8")
    assert "does-not-exist.mmdb" in str(excinfo.value)


# --------------------------------------------------------------------------
# Sanity: GeoPoint shape unchanged
# --------------------------------------------------------------------------


def test_geopoint_is_frozen_dataclass():
    """The dataclass needs to be hashable (frozen) so it can be used in
    @lru_cache return values without issues. Verify that hasn't drifted."""
    g = GeoPoint(1.0, 2.0, "US", None)
    with pytest.raises((AttributeError, Exception)):
        g.lat = 3.0  # frozen=True forbids mutation
    # And it should be hashable
    assert hash(g) is not None


def test_geopoint_equality_by_value():
    g1 = GeoPoint(50.0, 8.0, "DE", "Frankfurt")
    g2 = GeoPoint(50.0, 8.0, "DE", "Frankfurt")
    assert g1 == g2
