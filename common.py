"""Shared helpers: read messy real-world files safely, never write outside the output folder, never crash on one bad row."""
import csv, hashlib, io, json, math, os, re, sys
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
IN = os.environ.get("AFK_INPUT") or os.path.join(HERE, "sample")      # app.py points these at its own working copy
OUT = os.environ.get("AFK_OUT") or os.path.join(HERE, "out")


def read_text(path):
    """Text of a file. Handles the invisible marker Excel puts at the start of its exports."""
    return open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").replace("\r", "\n")


def read_rows(path):
    """Rows of a CSV as dictionaries: trimmed, blank rows dropped, comma or semicolon separated."""
    text = read_text(path)
    first = text.split("\n", 1)[0]
    sep = ";" if first.count(";") > first.count(",") else ","
    out = []
    for row in csv.DictReader(io.StringIO(text), delimiter=sep):
        clean = {(k or "").strip().lower(): (v or "").strip() if isinstance(v, str) else "" for k, v in row.items() if k}
        if any(clean.values()):
            out.append(clean)
    return out


def read_json(path):
    return json.loads(read_text(path))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def one_line(value):
    """Any value as a single trimmed line (no line breaks that could break a header or a calendar file)."""
    return " ".join(str(value if value is not None else "").split())


def slug(value, fallback="item"):
    """A safe file or folder name made from user text. Never empty, never a path."""
    s = re.sub(r"[^a-z0-9]+", "-", one_line(value).lower()).strip("-")[:80].strip("-")
    if not s:
        s = f"{fallback}-{hashlib.sha1(one_line(value).encode('utf-8')).hexdigest()[:8]}"
    return s


def number(value, what="value"):
    """A number from text people really type: '7,5', '8h', '$9,000', ' 12 '."""
    s = one_line(value).replace(" ", "")
    s = re.sub(r"^[$€£]|(h|hrs|hours)$", "", s, flags=re.I)
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    elif s.count(",") == 1 and "." not in s:
        s = s.replace(",", ".")
    try:
        n = float(s)
    except ValueError:
        raise ValueError(f"{what} '{one_line(value)}' is not a number")
    if not math.isfinite(n):
        raise ValueError(f"{what} '{one_line(value)}' is not a number")
    return n


def a_date(value, what="date"):
    s = one_line(value)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"{what} '{s}' is not a date (use YYYY-MM-DD)")


def a_datetime(value, what="date and time"):
    s = one_line(value).replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"{what} '{s}' is not a date and time (use YYYY-MM-DD HH:MM)")


def yes(value):
    return one_line(value).lower() in ("yes", "y", "true", "1", "paid", "oui")


def need(record, *fields):
    """Raise a plain-words error if a record is missing something."""
    missing = [f for f in fields if not one_line(record.get(f, "") if not isinstance(record.get(f), (list, dict)) else "x")]
    if missing:
        raise ValueError("missing " + ", ".join(missing))


class Problems:
    """Rows that could not be handled, with the reason. The run carries on and reports them at the end."""

    def __init__(self):
        self.items = []

    def add(self, where, why):
        self.items.append((one_line(where) or "(no name)", one_line(why)))

    def save(self):
        path = os.path.join(OUT, "problems.txt")
        if self.items:
            write(path, "These rows were skipped. Fix them and run again.\n\n" + "".join(f"- {w}: {y}\n" for w, y in self.items))
        elif os.path.exists(path):
            os.remove(path)

    def tail(self):
        return f" {len(self.items)} skipped, see problems.txt." if self.items else ""


def stop(message):
    """End the run with one plain sentence, not a wall of code."""
    print(message)
    sys.exit(1)
