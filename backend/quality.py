from collections import Counter
import re

COUNTRIES = {
    "Australia": ("au",), "Canada": ("ca",), "France": ("fr",),
    "Germany": ("de", "deutschland"), "India": ("in",),
    "Netherlands": ("nl",), "Singapore": ("sg",), "Spain": ("es", "espana", "españa"),
    "United Kingdom": ("uk", "gb"), "United States": ("us", "usa", "united states of america"),
}
STATUSES = {
    "In Use": ("assigned",), "In Stock": ("instock", "spare"),
    "In Repair": ("under repair",), "Retired": (),
}


def key(value):
    return " ".join(re.sub(r"[.]", "", str(value or "").casefold()).replace("-", " ").split())


def canonical(value, options):
    return next((label for label, aliases in options.items() if key(value) in (key(label), *(key(alias) for alias in aliases))), None)


def issues_for(rows):
    serials = Counter(
        row["serial_number"].strip().casefold() for row in rows
        if row["serial_number"] and row["serial_number"].strip()
    )
    for row in rows:
        for field, options in (("country", COUNTRIES), ("status", STATUSES)):
            value = row[field]
            expected = canonical(value, options)
            if expected and value != expected:
                yield row, field, "variant", expected
        serial = (row["serial_number"] or "").strip()
        if not serial:
            yield row, "serial_number", "missing", None
        elif serials[serial.casefold()] > 1:
            yield row, "serial_number", "duplicate", None
        if row["purchase_date"] and row["warranty_end"] and row["warranty_end"] < row["purchase_date"]:
            yield row, "warranty_end", "before_purchase", None
