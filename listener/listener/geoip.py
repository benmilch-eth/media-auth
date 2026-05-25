"""geoip.py — IP-to-GeoPoint resolution via MaxMind GeoLite2-City.

The listener calls geoip.lookup(peer_ip) once per observed peer announcement.
The result feeds peers.cluster_centroid which uses (lat, lon). None means "we
can't place this IP" — peers.cluster_centroid filters None peers out cleanly,
so callers don't need to special-case unresolved IPs.

See docs/prototype-scope-v1.md §3 (Dependencies > GeoIP) and §6.11.
Build step S10.

================================================================================
LOCAL-TEST STRATEGY — read this before writing tests against this module
================================================================================

Two test surfaces live here, with different requirements:

1. ROUTABILITY + RECORD-PARSING LOGIC.
   The "is this IP worth trying to look up" filter (_is_routable) and the
   "MaxMind dict → GeoPoint" parser (_parse_record) are pure functions.
   Tests cover them with synthetic inputs only — no MMDB file needed. This is
   the bulk of what tests/test_geoip.py exercises and the reason most of this
   module is testable without infrastructure.

2. ACTUAL MMDB LOOKUP.
   The MMDB-backed GeoIPResolver class wraps maxminddb.Reader. Testing it
   end-to-end needs an MMDB file. Two options:

   (a) StubGeoIPResolver (recommended for unit tests).
       In-memory dict[ip → GeoPoint]. Drop-in for the production resolver.
       Used by tests/test_geoip.py and exposed for any other test that
       needs deterministic geo without filesystem dependency.

   (b) Real MMDB file (recommended for one-off integration check by Ben).
       Download the test MMDB from MaxMind's public test corpus:
           https://github.com/maxmind/MaxMind-DB/blob/main/test-data/GeoIP2-City-Test.mmdb
       It's ~50KB, CC-BY-SA-4.0 licensed (so we cannot bundle it in this
       repo without attribution disclosures, but Ben can pull it locally).
       Known IPs in that test DB include 81.2.69.142 → London, GB. Use it
       to validate the full path once before relying on the resolver.

How to acquire the REAL GeoLite2-City.mmdb for production use:

    1. Sign up free at https://www.maxmind.com/en/geolite2/signup
    2. Confirm email; MaxMind issues a free license key.
    3. Download the latest GeoLite2-City.mmdb from your account dashboard
       (or via geoipupdate, MaxMind's official CLI updater).
    4. Place at the path pointed to by GEOIP_DB_PATH env var. Default is
       listener/data/geolite2-city.mmdb (gitignored).
    5. MaxMind updates GeoLite2 weekly. For the experiment window (Phase 1)
       a single fresh download is fine; for ongoing production, geoipupdate
       on a weekly cron is the right pattern.

License note: GeoLite2 is free but requires attribution in the deployed
verifier UI. Don't strip the "Powered by GeoLite2" footer once we ship.

================================================================================
ENV CONFIGURATION
================================================================================

GEOIP_DB_PATH        Path to the .mmdb file. Default: listener/data/
                     geolite2-city.mmdb relative to this file.

The default is intentionally repo-relative, not /opt/cowork/secrets/, so
that local dev works after one `download_geoip.ps1` run. Production main
deployments override via env var.

================================================================================
THREAD / ASYNC SAFETY
================================================================================

maxminddb.Reader is thread-safe for reads. The module-level lookup() uses
functools.lru_cache which is also thread-safe. Calling lookup() concurrently
from the listener's async event loop is fine — no synchronization needed.
"""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Protocol


# Default path is relative to the listener package — listener/data/geolite2-city.mmdb.
# .mmdb is gitignored. download_geoip.ps1 (in scripts/) puts the file there.
_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "geolite2-city.mmdb"


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lon: float
    country: str
    city: Optional[str]


# --------------------------------------------------------------------------
# Routability filter
# --------------------------------------------------------------------------


def _is_routable(ip: str) -> bool:
    """True iff `ip` is a globally-routable IPv4 or IPv6 address.

    Returns False for empty strings, malformed IPs, RFC1918 / loopback /
    link-local / multicast / unspecified / reserved / IPv6-ULA — anything
    that cannot be a public peer endpoint. This is the cheap pre-filter
    before we waste an MMDB lookup.
    """
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except (ValueError, TypeError):
        return False
    # is_global alone admits multicast and some reserved ranges in Python 3.10+;
    # peers are always unicast, so explicitly exclude those.
    if addr.is_multicast or addr.is_unspecified or addr.is_reserved:
        return False
    return addr.is_global


# --------------------------------------------------------------------------
# MMDB record → GeoPoint parser
# --------------------------------------------------------------------------


def _parse_record(record: dict[str, Any]) -> Optional[GeoPoint]:
    """Convert a maxminddb GeoLite2-City record dict to a GeoPoint.

    Returns None if the record lacks location.latitude/longitude (some IPs
    resolve to country only — for our purposes that's "unresolved" since
    the cluster math needs lat/lon).

    Defensive against missing keys at every level — MaxMind's record shape
    has optional fields and we shouldn't crash on the slightly-anomalous ones.
    """
    location = record.get("location") or {}
    lat = location.get("latitude")
    lon = location.get("longitude")
    if lat is None or lon is None:
        return None

    country_data = record.get("country") or {}
    country = country_data.get("iso_code") or ""

    city_data = record.get("city") or {}
    city_names = city_data.get("names") or {}
    city: Optional[str] = city_names.get("en")  # may be None

    return GeoPoint(lat=float(lat), lon=float(lon), country=country, city=city)


# --------------------------------------------------------------------------
# Resolver protocol + implementations
# --------------------------------------------------------------------------


class _Resolver(Protocol):
    """Minimal interface for a GeoIP resolver. Production uses the
    MMDB-backed GeoIPResolver; tests substitute StubGeoIPResolver."""

    def lookup(self, ip: str) -> Optional[GeoPoint]: ...


class GeoIPResolver:
    """Real maxminddb-backed resolver.

    Opens the MMDB lazily on first lookup so that constructing the resolver
    never raises FileNotFoundError — only `.lookup()` does. That matters
    because the listener constructs a resolver during ListenerContext build
    and may not actually need it during tests / mock runs.
    """

    def __init__(self, db_path: Path | str = _DEFAULT_DB_PATH) -> None:
        self._db_path = Path(db_path)
        self._reader: Any = None  # maxminddb.Reader, opened lazily

    def _get_reader(self) -> Any:
        if self._reader is None:
            # File existence check FIRST so missing-MMDB raises FileNotFoundError
            # before we attempt to import maxminddb. This makes the failure
            # mode obvious ("you didn't put the file there") rather than
            # confusing ("a dep is missing") for the common error case.
            if not self._db_path.exists():
                raise FileNotFoundError(
                    f"GeoLite2 MMDB not found at {self._db_path}. "
                    f"Set GEOIP_DB_PATH or download per geoip.py docstring."
                )
            import maxminddb  # local import — avoid hard dep at module load

            self._reader = maxminddb.open_database(str(self._db_path))
        return self._reader

    def lookup(self, ip: str) -> Optional[GeoPoint]:
        """Look up `ip` against the MMDB. Returns None if the IP is not
        in the DB. Caller is expected to filter routability first via
        the public module-level lookup() function — this method does not
        re-filter.

        Note on error semantics: FileNotFoundError from a missing MMDB
        file propagates (the operator's "you didn't put the file there"
        error). Per-IP read errors (malformed IP, corrupt record) are
        swallowed to None so a single bad peer can't kill the listener.
        """
        # Open the reader OUTSIDE the try/except so FileNotFoundError on
        # the MMDB file is not swallowed by the OSError clause below
        # (FileNotFoundError is a subclass of OSError).
        reader = self._get_reader()
        try:
            record = reader.get(ip)
        except (ValueError, OSError):
            return None
        if record is None:
            return None
        return _parse_record(record)

    def close(self) -> None:
        if self._reader is not None:
            self._reader.close()
            self._reader = None


class StubGeoIPResolver:
    """In-memory dict-backed resolver for tests.

    Drop-in for GeoIPResolver. Returns whatever's in the mapping; None
    for IPs not present. Does NOT enforce routability — call the
    module-level lookup() if you want that filter, or use this directly
    if testing internal helpers.
    """

    def __init__(self, mapping: Optional[dict[str, GeoPoint]] = None) -> None:
        self._mapping: dict[str, GeoPoint] = dict(mapping or {})

    def lookup(self, ip: str) -> Optional[GeoPoint]:
        return self._mapping.get(ip)

    def set(self, ip: str, geo: GeoPoint) -> None:
        self._mapping[ip] = geo

    def close(self) -> None:
        self._mapping.clear()


# --------------------------------------------------------------------------
# Module-level singleton + public lookup()
# --------------------------------------------------------------------------


_default_resolver: Optional[_Resolver] = None


def _get_default_resolver() -> _Resolver:
    """Lazily instantiate the production resolver from GEOIP_DB_PATH."""
    global _default_resolver
    if _default_resolver is None:
        path = os.environ.get("GEOIP_DB_PATH", str(_DEFAULT_DB_PATH))
        _default_resolver = GeoIPResolver(path)
    return _default_resolver


def set_default_resolver(resolver: Optional[_Resolver]) -> None:
    """Replace (or reset to None) the module-level resolver. Test hook.

    Pass None to force re-construction from env on next lookup().
    Always clears the lookup() lru_cache so stale results don't bleed
    across tests.
    """
    global _default_resolver
    _default_resolver = resolver
    lookup.cache_clear()


@lru_cache(maxsize=10000)
def lookup(ip: str) -> Optional[GeoPoint]:
    """Public lookup. Routability-filters the IP, then delegates to the
    module's default resolver. Caches results (including None) per process.

    Production: returns the MMDB-derived GeoPoint, or None for private /
    loopback / IPv6-ULA / unresolvable IPs.

    Test: with set_default_resolver(StubGeoIPResolver(...)), returns the
    test data, still subject to routability filtering.
    """
    if not _is_routable(ip):
        return None
    return _get_default_resolver().lookup(ip)
