"""Material presets as data: dial stop -> label/pressure/passes.

Presets live in ``cricut_link/materials/<machine>.json`` so users can add
their own without touching code. Schema:

    {
      "machine": "...", "machine_type": 10,
      "dial_stops": {
        "3": {"label": "Paper", "pressure": 157, "passes": 1}
      },
      "defaults": {"pressure": 157, "passes": 1}
    }

Validation is strict on purpose: unknown dial stops are ignored (the wheel
only has 16), missing fields fall back to ``defaults``, and pressures outside
1..400 raise ValueError - a typo should not gouge the mat.
"""

from __future__ import annotations

import json
import os

MIN_PRESSURE = 1
MAX_PRESSURE = 400
DIAL_STOPS = range(1, 17)


class MaterialError(ValueError):
    pass


def presets_dir():
    # named presets/ to avoid shadowing this module as a namespace package
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")


def presets_path(machine="explore_air2"):
    return os.path.join(presets_dir(), "%s.json" % machine)


def load(machine="explore_air2"):
    """Load and validate a preset file; raises MaterialError on bad data."""
    path = presets_path(machine)
    if not os.path.exists(path):
        raise MaterialError("no material presets for %r (%s)" % (machine, path))
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except ValueError as exc:
        raise MaterialError("%s is not valid JSON: %s" % (path, exc))
    _validate(data, path)
    return data


def _validate_pressure(value, where):
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise MaterialError("%s: pressure must be an integer" % where)
    if not MIN_PRESSURE <= value <= MAX_PRESSURE:
        raise MaterialError(
            "%s: pressure %d outside %d..%d"
            % (where, value, MIN_PRESSURE, MAX_PRESSURE)
        )
    return value


def _validate(data, path):
    if not isinstance(data, dict):
        raise MaterialError("%s: preset must be a JSON object" % path)
    stops = data.get("dial_stops")
    if not isinstance(stops, dict):
        raise MaterialError("%s: missing dial_stops" % path)
    for key, stop in stops.items():
        try:
            dial = int(key)
        except (TypeError, ValueError):
            raise MaterialError("%s: dial stop %r is not an integer" % (path, key))
        if dial not in DIAL_STOPS:
            raise MaterialError("%s: dial stop %d outside 1..16" % (path, dial))
        if not isinstance(stop, dict):
            raise MaterialError("%s: dial stop %d must be an object" % (path, dial))
        if "pressure" in stop:
            _validate_pressure(stop["pressure"], "%s dial %d" % (path, dial))
        if "passes" in stop:
            try:
                if int(stop["passes"]) < 1:
                    raise ValueError
            except (TypeError, ValueError):
                raise MaterialError("%s: dial %d passes must be >= 1" % (path, dial))
    defaults = data.get("defaults", {})
    if "pressure" in defaults:
        _validate_pressure(defaults["pressure"], "%s defaults" % path)
    if "passes" in defaults:
        try:
            if int(defaults["passes"]) < 1:
                raise ValueError
        except (TypeError, ValueError):
            raise MaterialError("%s: defaults passes must be >= 1" % path)


def _stop(data, dial):
    stops = data.get("dial_stops", {})
    return stops.get(str(int(dial)), {})


def label_for_dial(data, dial, default=None):
    stop = _stop(data, dial)
    if "label" in stop:
        return stop["label"]
    return default if default is not None else "dial %d" % int(dial)


def pressure_for_dial(data, dial):
    """Pressure for a dial stop; falls back to defaults, then 157."""
    stop = _stop(data, dial)
    if "pressure" in stop:
        return _validate_pressure(stop["pressure"], "dial %d" % int(dial))
    return _validate_pressure(data.get("defaults", {}).get("pressure", 157), "defaults")


def passes_for_dial(data, dial):
    stop = _stop(data, dial)
    try:
        return max(
            1, int(stop.get("passes", data.get("defaults", {}).get("passes", 1)))
        )
    except (TypeError, ValueError):
        return 1
