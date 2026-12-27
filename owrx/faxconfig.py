"""Configuration helpers for the weather fax background decoder."""

from decimal import Decimal, InvalidOperation
import re


def parse_fax_frequencies(value):
    """Parse comma/whitespace-separated USB dial frequencies in kHz to Hz."""
    if not isinstance(value, str):
        raise ValueError("Enter USB dial frequencies in kHz separated by commas or spaces.")
    frequencies = set()
    for token in re.split(r"[\s,]+", value.strip()):
        if not token:
            continue
        try:
            if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,3})?", token):
                raise ValueError
            hz = Decimal(token) * 1000
            if not hz.is_finite() or not 1 <= hz <= 30_000_000 or hz != hz.to_integral_value():
                raise ValueError
            frequencies.add(int(hz))
        except (InvalidOperation, ValueError):
            raise ValueError("Enter frequencies from 0.001 to 30000 kHz, to the nearest Hz.") from None
    return sorted(frequencies)


def add_fax_dials(dials, frequencies, frequency_range, low_cut, high_cut):
    """Add only in-band, nonduplicate fax channels to existing service dials."""
    low, high = frequency_range
    existing = {d["frequency"] for d in dials if d["mode"] == "fax"}
    return dials + [
        {"mode": "fax", "frequency": freq}
        for freq in parse_fax_frequencies(frequencies)
        if freq not in existing and low <= freq and freq + low_cut >= low and freq + high_cut <= high
    ]
