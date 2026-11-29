"""Meeting debrief: turns a client-meeting transcript into the notes, the task list, the follow-up email and the client record.

Run:  python3 run.py            (reads sample/transcripts/*.txt and sample/clients.csv, writes out/)

It works by rules, not by a language model: cue phrases ("I'll send", "Omar, can you", "we're agreed"), speaker labels
and dates. Phrases like "by Friday", "next Tuesday", "end of month" and "in two weeks" are turned into real dates from
the meeting date. Every item keeps its timestamp so a person can check it against the transcript before anything is
sent. A transcript it cannot use is listed in out/problems.txt and the others still run.
"""
import calendar, csv, html, io, json, math, os, re
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import formataddr

from common import IN, OUT, Problems, a_date, one_line, read_rows, read_text, slug, stop, write

FOLDER = os.path.join(IN, "transcripts")
LINE = re.compile(r"^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*([^:\[\]]{1,40}):\s*(.*)$")
HEADER = re.compile(r"^(meeting|date|client|attendees)\s*:\s*(.*)$", re.I)

# ---------------------------------------------------------------- dates said out loud

MONTHS = "january february march april may june july august september october november december".split()
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_M, _D = "|".join(MONTHS), "|".join(DAYS)
SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split())}
SMALL.update({"a": 1, "an": 1, "couple of": 2, "few": 3})
_N = r"(\d{1,3}|" + "|".join(sorted(SMALL, key=len, reverse=True)) + r")"
_LEAD = r"(?:\b(?:by|on|before|until|for|due|no\s+later\s+than)\s+)?(?:the\s+)?"


def month_end(d, add=0):
    months = d.year * 12 + d.month - 1 + add
    y, m = divmod(months, 12)
    return date(y, m + 1, calendar.monthrange(y, m + 1)[1])


def add_months(d, n):
    last = month_end(d, n)
    return last.replace(day=min(d.day, last.day))


def day_month(day, month, year, after):
    """'20 March' with no year means the first 20 March on or after the meeting."""
    m = MONTHS.index(month.lower()) + 1
    try:
        if year:
            return date(int(year), m, int(day))
        d = date(after.year, m, int(day))
        return d if d >= after else date(after.year + 1, m, int(day))
    except ValueError:
        return None


def written_date(text):
    """A header date however it was typed: 2026-03-12, 12/03/2026, 12 March 2026, March 12, 2026."""
    s = one_line(text)
    m = re.fullmatch(rf"(?:(?:{_D}),?\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+({_M})\s+(\d{{4}})", s, re.I)
    if m:
        d = day_month(m.group(1), m.group(2), m.group(3), None)
    else:
        m = re.fullmatch(rf"({_M})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})", s, re.I)
        d = day_month(m.group(2), m.group(1), m.group(3), None) if m else a_date(s, "meeting date")
    if not d:
        raise ValueError(f"meeting date '{s}' is not a date (use YYYY-MM-DD)")
    return d


def resolve(s, meeting):
    """The date a spoken deadline means, counted from the meeting date. Returns (date, the words used, where they sit) or None."""
    wd = meeting.weekday()
    monday = meeting - timedelta(days=wd)

    def weekday(name):
        return DAYS.index(name.lower())

    def friday(base):                                    # the Friday of the week that starts on `base`
        return base + timedelta(days=4)

    rules = [
        (r"(\d{4}-\d{2}-\d{2})", lambda m: a_date(m.group(1))),
        (rf"(?:(?:{_D})\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_M})\b(?:\s+(\d{{4}}))?", lambda m: day_month(m.group(1), m.group(2), m.group(3), meeting)),
        (rf"({_M})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", lambda m: day_month(m.group(2), m.group(1), m.group(3), meeting)),
        (r"(?:the\s+)?end\s+of\s+next\s+month", lambda m: month_end(meeting, 1)),
        (r"(?:the\s+)?end\s+of\s+(?:the\s+|this\s+)?month|month[- ]end", lambda m: month_end(meeting)),
        (r"(?:the\s+)?end\s+of\s+next\s+week", lambda m: friday(monday + timedelta(days=7))),
        (r"(?:the\s+)?end\s+of\s+(?:the\s+|this\s+)?week", lambda m: friday(monday) if wd <= 4 else friday(monday + timedelta(days=7))),
        (rf"next\s+({_D})", lambda m: monday + timedelta(days=7 + weekday(m.group(1)))),
        (rf"(?:this\s+)?({_D})(?!['’]s)", lambda m: meeting + timedelta(days=(weekday(m.group(1)) - wd) % 7 or 7)),
        (r"tomorrow", lambda m: meeting + timedelta(days=1)),
        (r"today|(?:the\s+)?end\s+of\s+(?:the\s+)?day|close\s+of\s+business", lambda m: meeting),
        (r"(?:in|within)\s+a\s+fortnight", lambda m: meeting + timedelta(days=14)),
        (rf"(?:in|within)\s+{_N}\s+(day|week|month)s?", lambda m: add_months(meeting, count(m.group(1))) if m.group(2).lower() == "month"
            else meeting + timedelta(days=count(m.group(1)) * (7 if m.group(2).lower() == "week" else 1))),
        (r"next\s+week", lambda m: friday(monday + timedelta(days=7))),
        (r"the\s+(\d{1,2})(?:st|nd|rd|th)\b", lambda m: next_day_of_month(int(m.group(1)), meeting)),
    ]
    for pattern, work in rules:
        lead = "" if pattern.startswith("(?:in|within)") else _LEAD
        m = re.search(lead + r"(?<![\w-])(?:" + pattern + r")(?![\w-])", s, re.I)
        if not m:
            continue
        inner = re.search(pattern, m.group(0), re.I)
        try:
            d = work(inner)
        except (ValueError, OverflowError):
            d = None
        if d:
            return d, one_line(m.group(0)), m.span()
    return None


def count(word):
    return int(word) if word.isdigit() else SMALL[word.lower()]


def next_day_of_month(day, meeting):
    for add in (0, 1, 2):
        last = month_end(meeting, add)
        if day <= last.day and last.replace(day=day) >= meeting:
            return last.replace(day=day)
    return None


def long_date(d):
    return f"{d:%a} {d.day} {d:%B %Y}"


# ---------------------------------------------------------------- reading one transcript

def seconds(stamp):
    parts = [int(p) for p in stamp.split(":")]
    return parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]


def split_sentences(text):
    return [p.strip() for p in re.split(r"(?<=[.?!])\s+(?=[A-Z\"“(£$€\d])", one_line(text)) if p.strip()]


def parse(name, text):
    """Header and spoken lines of one transcript. Raises ValueError with a plain reason when it cannot be used."""
    head, lines = {}, []
    for raw in text.split("\n"):
        raw = raw.strip()
        m = LINE.match(raw)
        if m:
            lines.append(dict(stamp=m.group(1), speaker=one_line(m.group(2)), text=one_line(m.group(3))))
        elif not lines and HEADER.match(raw):
            h = HEADER.match(raw)
            head[h.group(1).lower()] = one_line(h.group(2))
        elif lines and raw:
            lines[-1]["text"] += " " + one_line(raw)          # a long remark that ran on to the next line
    need = [k.capitalize() + ":" for k in ("date", "client") if not head.get(k)]
    if need:
        raise ValueError("no header: it needs " + " and ".join(need) + " at the top (Meeting:, Date:, Client:, Attendees:)")
    when = written_date(head["date"])
    if not lines:
        raise ValueError("no spoken lines found (they look like [00:04:12] Dana: ...)")
    people = {}                                               # first name -> (full name, organisation)
    for part in re.split(r"[,;]\s*(?![^()]*\))", head.get("attendees", "")):
        m = re.match(r"\s*([^()]+?)\s*(?:\(([^()]*)\))?\s*$", part)
        if m and m.group(1):
            people.setdefault(m.group(1).split()[0].lower(), (one_line(m.group(1)), one_line(m.group(2) or "")))
    title = head.get("meeting") or os.path.splitext(name)[0]
    return dict(file=name, title=title, date=when, client=head["client"], people=people, lines=lines,
                attendees=[f"{n} ({o})" if o else n for n, o in people.values()])


VERBS = ("send|share|draft|book|schedule|confirm|review|prepare|update|check|follow up|set up|write|email|call|circulate|deliver|finalise|finalize|sign|"
         "provide|put together|look into|chase|arrange|organise|organize|create|build|fix|raise|pull|talk to|speak to|ask|forward|order|test|get|upload|"
         "collect|brief|invoice|print|renew|add|remove|record|publish|translate")
DECISION = re.compile(r"\bwe(?:['’]ve|\s+have)?\s+decided\b|\bdecision\s+is\b|\blet['’]s\s+go\s+with\b|\bwe(?:['’]ll|\s+will)\s+go\s+with\b|\bwe(?:['’]re|\s+are)\s+going\s+with\b|"
                      r"\bthat['’]s\s+(?:agreed|settled|decided)\b|\bagreed[,.:]|\bwe(?:['’]re|\s+are)\s+agreed\b|\bwe(?:['’]ve|\s+have)\s+agreed\b|\bit['’]s\s+(?:agreed|confirmed)\b|"
                      r"\bsigned\s+off\b|\bis\s+approved\b|\bis\s+capped\s+at\b", re.I)
AGREED = re.compile(DECISION.pattern + r"|\bconfirmed\b|\bsettled\s+on\b|\bbudget\s+(?:is|of)\b|\bcapped\s+at\b|\bgo\s+with\b", re.I)
RISK = re.compile(r"\bworr(?:y|ied|ies)\b|\bconcern(?:ed|s)?\b|\brisk\b|\bnervous\b|\bafraid\b|\bnot\s+comfortable\b|\buneasy\b|\btight\b|\b(?:might|could)\s+slip\b|"
                  r"\bblocker\b|\bthe\s+(?:problem|issue)\s+is\b|\bfalling\s+behind\b|\boverrun", re.I)
DEFER = re.compile(r"get\s+back\s+to\s+you|come\s+back\s+to\s+you|find\s+out|not\s+sure|don['’]t\s+know|do\s+not\s+know|let\s+me\s+check|(?:need|have)\s+to\s+check|"
                   r"I['’]ll\s+check|can['’]t\s+say|cannot\s+say|park\s+that|take\s+that\s+away", re.I)
MONEY = r"[£$€]\s?\d[\d,]*(?:\.\d+)?(?:k|m)?\b(?:\s+(?:a|per)\s+(?:month|year|quarter|week|day|sale|head))?"
THINGS = ("units|pages|videos|posts|sites|clinics|stores|shops|depots|days|weeks|months|hours|people|seats|licences|licenses|users|drivers|vans|pallets|emails|"
          "adverts|ads|sessions|rounds|pieces|items|boxes|orders|copies|languages")
FIGURE = re.compile(rf"{MONEY}|\b\d+(?:\.\d+)?\s?(?:%|percent)|\b\d[\d,]*\s+(?:{THINGS})\b", re.I)
SPOKEN_DATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_M})\b(?:\s+(\d{{4}}))?|\b({_M})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
STOPWORDS = set("the a an and or but so if of to in on for with at by from is are was were be been it its this that these those we you i they he she our your their "
                "as not no yes do does did have has had will would can could should there here then than them us me my about into over up out very just also "
                "one two which who what when how why all any some more most each".split())


def tidy_task(text, cut=None):
    if cut:
        text = text[:cut[0]] + " " + text[cut[1]:]
    text = re.split(r",\s+(?:or|so|because|then|but|which|after|before|if|once|it|the|they|this|that|we|you|I|that['’]s)\b|\s+so\s+(?:you|we|that)\b", one_line(text))[0]
    text = re.sub(r"\s+,", ",", one_line(text)).strip(" ,.;:?!-")
    text = re.sub(r"\s+please$", "", text, flags=re.I)
    return text[:1].upper() + text[1:] if text else ""


def find_action(s, speaker, names):
    """(owner first name or None, task as said) when the sentence commits someone to something."""
    who = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) or r"\x00"
    v = rf"((?:{VERBS})\b.*)"
    m = re.match(rf"(?:(?:and|so|ok|okay|great|thanks|right|good)[,.]?\s+)*({who}),?\s+(?:(?:can|could|will|would)\s+you\s+(?:please\s+)?|please\s+){v}", s, re.I)
    if m:
        return m.group(1), m.group(2), m.start(2), True
    if s.rstrip().endswith("?"):
        return None
    m = re.search(rf"\b({who})(?:\s+(?:will|is\s+going\s+to|can|has\s+to|needs\s+to)|['’]ll)\s+(?:also\s+)?{v}", s, re.I)
    if m:
        return m.group(1), m.group(2), m.start(2), False
    m = re.search(rf"(?:\bI['’]ll|\bI\s+will|\bI\s+can|\bI['’]m\s+going\s+to|\blet\s+me)\s+(?:also\s+|just\s+|then\s+)?{v}", s, re.I)
    if m:
        return speaker, m.group(1), m.start(1), False
    m = re.search(rf"(?:\bwe(?:\s+still)?\s+need\s+to|\bwe['’]ll\s+need\s+to|\bwe\s+have\s+to|\bsome(?:one|body)\s+(?:needs\s+to|should|has\s+to)|\bwe['’]ll|\bwe\s+will)\s+(?:also\s+)?{v}", s, re.I)
    if m:
        return None, m.group(1), m.start(1), False
    return None


def debrief(mt):
    """Everything the rules can find in one meeting. Each item carries the timestamp and the sentence it came from."""
    people, client = mt["people"], mt["client"].lower()
    names = {k for k in people} | {l["speaker"].split()[0].lower() for l in mt["lines"]}

    def full(first):
        return people.get(first.lower(), (first[:1].upper() + first[1:], ""))[0]

    def side(speaker):
        return people.get(speaker.split()[0].lower(), ("", ""))[1].lower() == client

    decisions, actions, questions, figures, risks, scored = [], [], [], [], [], []
    words_all = [w for l in mt["lines"] for w in re.findall(r"[a-z']+", l["text"].lower()) if w not in STOPWORDS and len(w) > 2]
    freq = {w: words_all.count(w) for w in set(words_all)}
    top = max(freq.values()) if freq else 1
    for i, line in enumerate(mt["lines"]):
        speaker = full(line["speaker"].split()[0]) if line["speaker"] else "Unknown"
        for s in split_sentences(line["text"]):
            base = dict(time=line["stamp"], speaker=speaker, quote=s)
            n_words = len(s.split())
            marks = 0.0
            act = find_action(s, line["speaker"].split()[0], names)
            if act:
                owner, said, at, asked = act
                due = resolve(s[at:], mt["date"])
                task = tidy_task(said, due[2] if due else None)
                if task:
                    needs = ([] if owner else ["needs an owner"]) + ([] if due else ["needs a date"])
                    actions.append(dict(base, owner=full(owner) if owner else "", task=task, due=due[0].isoformat() if due else "",
                                        said_as=due[1] if due else "", status=", ".join(needs) or "ok"))
                    marks += 2
            if n_words >= 4 and DECISION.search(s) and not s.endswith("?"):
                decisions.append(dict(base, text=s))
                marks += 3
            if AGREED.search(s) and not s.endswith("?"):
                found = [one_line(m.group(0)) for m in FIGURE.finditer(s)]
                for m in SPOKEN_DATE.finditer(s):
                    d = day_month(m.group(1) or m.group(5), m.group(2) or m.group(4), m.group(3), mt["date"])
                    if d:
                        found.append(long_date(d))
                if found:
                    figures.append(dict(base, figures=found))
                    marks += 2
            if RISK.search(s) and not s.endswith("?"):
                risks.append(dict(base, text=s))
                marks += 1.5
            if s.endswith("?") and n_words >= 4 and side(line["speaker"]) and not (act and act[3]):
                nxt = mt["lines"][i + 1] if i + 1 < len(mt["lines"]) else None
                if nxt is None:
                    why = "the meeting ended before anyone replied"
                elif side(nxt["speaker"]):
                    why = "the talk moved on before our side replied"
                elif DEFER.search(nxt["text"]):
                    why = "we said we would come back on it"
                else:
                    why = ""
                if why:
                    questions.append(dict(base, text=s, why=why))
                    marks += 1
            tokens = {w for w in re.findall(r"[a-z']+", s.lower()) if w in freq}
            weight = sum(freq[w] for w in tokens) / (top * math.sqrt(len(tokens) + 1)) if tokens else 0
            if n_words >= 6 and not s.endswith("?"):
                scored.append((round(marks + weight, 4), len(scored), dict(base, text=s)))
    best = sorted(scored, key=lambda x: (-x[0], x[1]))[:5]
    summary = [x[2] for x in sorted(best, key=lambda x: x[1])]
    return dict(decisions=decisions, actions=actions, questions=questions, figures=figures, risks=risks, summary=summary)


# ---------------------------------------------------------------- the files for one meeting

def notes_md(mt, d, mail_note):
    out = [f"# {mt['title']}", "", f"- Date: {long_date(mt['date'])}", f"- Client: {mt['client']}", f"- Attendees: {', '.join(mt['attendees']) or 'not listed'}",
           f"- Source: {mt['file']}", f"- Follow-up email: {mail_note}", "", "Draft notes made by rules from the transcript. Check each line against its timestamp before sharing.", ""]

    def section(title, rows, empty):
        out.extend([f"## {title}", ""] + (rows or [empty]) + [""])

    section("Summary", [f"- [{x['time']}] {x['speaker']}: {x['text']}" for x in d["summary"]], "Nothing long enough to summarise.")
    section("Decisions", [f"- [{x['time']}] {x['text']} ({x['speaker']})" for x in d["decisions"]], "No decision was found.")
    section("Action items", [f"- [{x['time']}] {x['owner'] or 'NEEDS AN OWNER'}: {x['task']}"
                             + (f" (due {x['due']}, said as \"{x['said_as']}\")" if x["due"] else " (NEEDS A DATE)") for x in d["actions"]], "No action item was found.")
    section("Open questions from the client", [f"- [{x['time']}] {x['speaker']}: {x['text']} ({x['why']})" for x in d["questions"]], "Every client question got a reply in the meeting.")
    section("Numbers agreed", [f"- [{x['time']}] {', '.join(x['figures'])}: {x['quote']} ({x['speaker']})" for x in d["figures"]], "No agreed number was found.")
    section("Risks and worries", [f"- [{x['time']}] {x['speaker']}: {x['text']}" for x in d["risks"]], "No worry was raised in recognisable words.")
    return "\n".join(out)


def safe_cell(v):
    v = one_line(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v        # a spreadsheet must never run a cell as a formula


def tasks_csv(mt, d):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["meeting", "meeting_date", "client", "timestamp", "owner", "task", "due", "said_as", "status", "said_by", "quote"])
    for a in d["actions"]:
        w.writerow([safe_cell(x) for x in (mt["title"], mt["date"].isoformat(), mt["client"], a["time"], a["owner"], a["task"], a["due"], a["said_as"],
                                           a["status"], a["speaker"], a["quote"])])
    return buf.getvalue()


def follow_up(mt, d, contact):
    first = contact["contact"].split()[0] if contact["contact"] else "there"
    body = [f"Hi {first},", "", f"Thank you for the time on {long_date(mt['date'])}. Here is what I took from \"{mt['title']}\". Please tell me if I have anything wrong.", ""]
    if d["decisions"]:
        body += ["What we decided"] + [f"- {x['text']}" for x in d["decisions"]] + [""]
    if d["actions"]:
        body.append("Who does what, by when")
        for a in d["actions"]:
            when = f"by {long_date(date.fromisoformat(a['due']))}" if a["due"] else "date to be agreed"
            body.append(f"- {a['owner'] or 'Owner to be agreed'}: {a['task']} ({when})")
        body.append("")
    if d["questions"]:
        body += ["Questions we still owe you an answer on"] + [f"- {x['text']}" for x in d["questions"]] + [""]
    body += ["Best regards,", contact["owner"] or "The team"]
    mail = EmailMessage()
    mail["To"] = formataddr((one_line(contact["contact"]), contact["email"]))
    mail["From"] = formataddr((one_line(contact["owner"]) or "The team", "team@example.com"))
    mail["Subject"] = one_line(f"Follow-up: {mt['title']} ({long_date(mt['date'])})")
    mail.set_content("\n".join(body) + "\n")
    return bytes(mail)


def crm_note(mt, d, contact, mail_note):
    return json.dumps({
        "client": mt["client"], "contact": contact["contact"] if contact else "", "email": contact["email"] if contact else "",
        "account_owner": contact["owner"] if contact else "", "meeting": mt["title"], "date": mt["date"].isoformat(), "attendees": mt["attendees"],
        "source_file": mt["file"], "follow_up_email": mail_note, "status": "draft, to be reviewed by a person",
        "summary": [x["text"] for x in d["summary"]],
        "decisions": [{"time": x["time"], "text": x["text"], "said_by": x["speaker"]} for x in d["decisions"]],
        "action_items": [{k: a[k] for k in ("time", "owner", "task", "due", "said_as", "status")} for a in d["actions"]],
        "open_questions": [{"time": x["time"], "asked_by": x["speaker"], "text": x["text"], "why_open": x["why"]} for x in d["questions"]],
        "agreed_numbers": [{"time": x["time"], "figures": x["figures"], "quote": x["quote"]} for x in d["figures"]],
        "risks": [{"time": x["time"], "raised_by": x["speaker"], "text": x["text"]} for x in d["risks"]]}, indent=2, ensure_ascii=False) + "\n"


def ics_text(v):
    return one_line(v).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def fold(line):
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > (75 if not out else 74):
            out.append(cur)
            cur = ""
        cur += ch
    return "\r\n ".join(out + [cur])


def calendar_file(meetings):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//afk-automations//meeting-debrief//EN", "CALSCALE:GREGORIAN"]
    for mt in meetings:
        for n, a in enumerate(mt["found"]["actions"], 1):
            if not a["due"]:
                continue
            day = date.fromisoformat(a["due"])
            lines += ["BEGIN:VEVENT", f"UID:{mt['slug']}-{n}@afk-automations", f"DTSTAMP:{mt['date']:%Y%m%d}T000000Z", f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}", f"SUMMARY:{ics_text((a['owner'] or 'Needs an owner') + ': ' + a['task'] + ' (' + mt['client'] + ')')}",
                      f"DESCRIPTION:{ics_text('From ' + mt['title'] + ' on ' + long_date(mt['date']) + ', at ' + a['time'] + '. Said: ' + a['quote'])}", "END:VEVENT"]
    return "\r\n".join(fold(l) for l in lines + ["END:VCALENDAR"]) + "\r\n"


# ---------------------------------------------------------------- the report page

CSS = """
:root{color-scheme:light dark;--ink:#1d1d1f;--mute:#6e6e73;--line:rgba(0,0,0,.1);--card:rgba(255,255,255,.68);--accent:#0071e3;--tint:rgba(0,113,227,.1);--bg:#f5f5f7;--w1:rgba(0,113,227,.22);--w2:rgba(90,200,250,.2);--w3:rgba(142,142,147,.16);--shadow:0 1px 2px rgba(0,0,0,.04),0 14px 34px rgba(0,0,0,.07)}
@media(prefers-color-scheme:dark){:root{--ink:#f5f5f7;--mute:#a1a1a6;--line:rgba(255,255,255,.14);--card:rgba(44,44,48,.6);--accent:#2997ff;--tint:rgba(41,151,255,.16);--bg:#0a0a0c;--w1:rgba(0,113,227,.3);--w2:rgba(90,200,250,.13);--w3:rgba(99,99,102,.22);--shadow:0 1px 2px rgba(0,0,0,.3),0 14px 34px rgba(0,0,0,.35)}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",system-ui,"Helvetica Neue",Arial,sans-serif;color:var(--ink);background:var(--bg);-webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums}
.wash{position:fixed;top:0;right:0;bottom:0;left:0;z-index:-1;background:radial-gradient(58% 46% at 10% 0%,var(--w1),transparent 72%),radial-gradient(48% 42% at 96% 8%,var(--w2),transparent 72%),radial-gradient(70% 50% at 50% 104%,var(--w3),transparent 72%)}
main{max-width:1040px;margin:0 auto;padding:30px 20px 56px}
h1{font-size:30px;line-height:1.15;letter-spacing:-.02em;margin:0 0 6px;font-weight:700}
h2{font-size:19px;letter-spacing:-.01em;margin:0;font-weight:650;overflow-wrap:anywhere}
h3{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute);margin:22px 0 8px;font-weight:600}
p{margin:0}.lead{color:var(--mute);max-width:70ch}.note{margin-top:10px;font-size:13.5px;color:var(--mute);max-width:78ch}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:20px 22px;margin-top:14px;box-shadow:var(--shadow);-webkit-backdrop-filter:blur(26px) saturate(180%);backdrop-filter:blur(26px) saturate(180%)}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:22px}.kpis .card{margin:0;padding:16px 18px}
.kpi-l{font-size:12.5px;color:var(--mute);font-weight:500}.kpi-n{font-size:30px;line-height:1.15;font-weight:700;letter-spacing:-.02em;margin-top:4px}.kpi-s{font-size:12.5px;color:var(--mute);margin-top:4px}
.head{display:flex;gap:12px;align-items:flex-start;justify-content:space-between}.sub{color:var(--mute);font-size:13.5px;margin-top:3px;overflow-wrap:anywhere}
.pill{display:inline-block;font-size:12.5px;font-weight:600;padding:4px 11px;border-radius:999px;border:1px solid var(--line);color:var(--mute);overflow-wrap:anywhere}.pill.on{color:var(--accent);background:var(--tint);border-color:transparent}
.tag{display:inline-block;font-size:11.5px;font-weight:700;letter-spacing:.02em;padding:1px 8px;border-radius:999px;color:var(--accent);background:var(--tint);white-space:nowrap;margin:1px 4px 1px 0}
.t{font-size:12.5px;color:var(--mute);white-space:nowrap;font-variant-numeric:tabular-nums}
ul.items{list-style:none;margin:0;padding:0}ul.items li{display:grid;grid-template-columns:74px minmax(0,1fr);gap:10px;padding:8px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}ul.items li:first-child{border-top:0}
ul.items small{display:block;color:var(--mute);font-size:13px}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:14px}th{font-size:12px;color:var(--mute);font-weight:600;text-align:left;padding:6px 12px 6px 0;white-space:nowrap}td{padding:9px 12px 9px 0;border-top:1px solid var(--line);vertical-align:top;overflow-wrap:anywhere}td.n{white-space:nowrap}td.task{min-width:170px}
.cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 28px}
svg{display:block;width:100%;max-width:780px;height:auto;margin-top:8px}svg text{font-family:inherit;fill:var(--ink)}svg .m{fill:var(--mute)}svg .ln{stroke:var(--line);stroke-width:1.5}svg .ac{fill:var(--accent)}svg .zone{fill:var(--tint)}svg .ring{fill:var(--bg);stroke:var(--accent);stroke-width:2.2}svg .gr{fill:var(--mute)}
ul.plain{margin:6px 0 0;padding-left:18px}ul.plain li{padding:2px 0;overflow-wrap:anywhere}footer{margin-top:26px;font-size:12.5px;color:var(--mute)}
@media(max-width:720px){main{padding:22px 14px 44px}h1{font-size:25px}.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kpi-n{font-size:26px}.card{padding:16px;border-radius:18px}.head{flex-direction:column;gap:8px}.cols{grid-template-columns:1fr}ul.items li{grid-template-columns:66px minmax(0,1fr)}}
"""


def meeting_map(mt):
    """Where in the meeting each kind of item came up: one lane per kind, a different shape per lane."""
    d, end = mt["found"], max(1, max(seconds(l["stamp"]) for l in mt["lines"]))
    lanes = [("Decisions", d["decisions"], "sq"), ("Action items", d["actions"], "dot"), ("Open questions", d["questions"], "dia"), ("Worries", d["risks"], "tri")]
    L, R, H = 132, 622, 26
    out = [f"<svg viewBox='0 0 640 {H * 4 + 30}' role='img' aria-label='Where in the meeting each item came up'>"]
    for i, (label, items, shape) in enumerate(lanes):
        y = 16 + H * i
        out.append(f"<text x='0' y='{y + 4}' font-size='12.5'>{label}</text><text class='m' x='{L - 12}' y='{y + 4}' font-size='12' text-anchor='end'>{len(items)}</text>"
                   f"<line class='ln' x1='{L}' y1='{y}' x2='{R}' y2='{y}'/>")
        for it in items:
            x = L + (R - L) * seconds(it["time"]) / end
            if shape == "sq":
                out.append(f"<rect class='ac' x='{x - 5:.1f}' y='{y - 5}' width='10' height='10' rx='2'/>")
            elif shape == "dot":
                out.append(f"<circle class='ring' cx='{x:.1f}' cy='{y}' r='5'/>" if it["status"] != "ok" else f"<circle class='ac' cx='{x:.1f}' cy='{y}' r='5'/>")
            elif shape == "dia":
                out.append(f"<rect class='gr' x='{x - 5:.1f}' y='{y - 5}' width='10' height='10' rx='1.5' transform='rotate(45 {x:.1f} {y})'/>")
            else:
                out.append(f"<path class='gr' d='M{x:.1f} {y - 6} L{x + 6:.1f} {y + 5} L{x - 6:.1f} {y + 5} Z'/>")
    base = 16 + H * 4 - 8
    last = mt["lines"][-1]["stamp"]
    out.append(f"<text class='m' x='{L}' y='{base + 14}' font-size='11'>start</text><text class='m' x='{R}' y='{base + 14}' font-size='11' text-anchor='end'>{html.escape(last)}</text></svg>")
    return "".join(out)


def workload(meetings):
    """Open tasks per person across all meetings, as bars. The bar for tasks nobody owns is drawn hollow and named in words."""
    counts = {}
    for mt in meetings:
        for a in mt["found"]["actions"]:
            counts[a["owner"] or "Needs an owner"] = counts.get(a["owner"] or "Needs an owner", 0) + 1
    if not counts:
        return "<p class='note'>No action items were found.</p>"
    rows = sorted(counts.items(), key=lambda kv: (kv[0] == "Needs an owner", -kv[1], kv[0]))
    top, L, R, H = max(counts.values()), 150, 596, 28
    out = [f"<svg viewBox='0 0 640 {H * len(rows) + 6}' role='img' aria-label='Action items per person'>"]
    for i, (who, n) in enumerate(rows):
        y, w = 4 + H * i, max(6, (R - L) * n / top)
        name = who if len(who) <= 20 else who[:19] + "…"
        bar = (f"<rect class='ring' x='{L + 1}' y='{y + 3}' width='{w - 2:.1f}' height='14' rx='7'/>" if who == "Needs an owner"
               else f"<rect class='ac' x='{L}' y='{y + 2}' width='{w:.1f}' height='16' rx='8'/>")
        out.append(f"<text x='0' y='{y + 15}' font-size='13'>{html.escape(name)}</text>{bar}<text x='{L + w + 8:.1f}' y='{y + 15}' font-size='13' font-weight='600'>{n}</text>")
    return "".join(out) + "</svg>"


def page(meetings, problems):
    e = html.escape
    acts = [a for mt in meetings for a in mt["found"]["actions"]]
    loose = [a for a in acts if a["status"] != "ok"]
    asks = sum(len(mt["found"]["questions"]) for mt in meetings)
    drafts = sum(1 for mt in meetings if mt["mailed"])
    kpis = [("Meetings read", len(meetings), f"{drafts} follow-up email{'' if drafts == 1 else 's'} drafted"),
            ("Action items", len(acts), f"{sum(1 for a in acts if a['due'])} with a date in the calendar file"),
            ("No owner or no date", len(loose), f"{sum(1 for a in acts if not a['owner'])} need an owner, {sum(1 for a in acts if not a['due'])} need a date"),
            ("Open client questions", asks, "asked in the meeting, not answered there")]
    cards = "".join(f"<div class='card'><div class='kpi-l'>{e(l)}</div><div class='kpi-n'>{n}</div><div class='kpi-s'>{e(s)}</div></div>" for l, n, s in kpis)

    def items(rows, text, empty):
        if not rows:
            return f"<p class='sub'>{e(empty)}</p>"
        return "<ul class='items'>" + "".join(f"<li><span class='t'>{e(x['time'])}</span><div>{text(x)}</div></li>" for x in rows) + "</ul>"

    blocks = ""
    for mt in meetings:
        d = mt["found"]
        rows = ""
        for a in d["actions"]:
            tags = "".join(f"<span class='tag'>{e(t.capitalize())}</span>" for t in a["status"].split(", ") if t != "ok")
            due = f"{e(long_date(date.fromisoformat(a['due'])))}<small style='display:block' class='t'>said as “{e(a['said_as'])}”</small>" if a["due"] else "<span class='tag'>Needs a date</span>"
            who = e(a["owner"]) if a["owner"] else "<span class='tag'>Needs an owner</span>"
            rows += f"<tr><td class='n t'>{e(a['time'])}</td><td>{who}</td><td class='task'>{e(a['task'])}</td><td>{due}</td></tr>"
        table = (f"<div class='scroll'><table><tr><th>At</th><th>Owner</th><th>Task</th><th>Due</th></tr>{rows}</table></div>" if rows else "<p class='sub'>No action item was found.</p>")
        blocks += (
            f"<section class='card'><div class='head'><div><h2>{e(mt['title'])}</h2><div class='sub'>{e(mt['client'])} · {e(long_date(mt['date']))} · {len(mt['people'])} attendees · {e(mt['file'])}</div></div>"
            f"<span class='pill{' on' if mt['mailed'] else ''}'>{e(mt['mail_note'])}</span></div>"
            f"<h3>Where it came up</h3>{meeting_map(mt)}"
            "<h3>Summary</h3>" + items(d["summary"], lambda x: f"{e(x['text'])}<small>{e(x['speaker'])}</small>", "Nothing long enough to summarise.")
            + f"<h3>Action items</h3>{table}<div class='cols'><div>"
            "<h3>Decisions</h3>" + items(d["decisions"], lambda x: f"{e(x['text'])}<small>{e(x['speaker'])}</small>", "No decision was found.")
            + "<h3>Numbers agreed</h3>" + items(d["figures"], lambda x: f"<b>{e(', '.join(x['figures']))}</b><small>{e(x['quote'])}</small>", "No agreed number was found.")
            + "</div><div><h3>Open questions from the client</h3>"
            + items(d["questions"], lambda x: f"{e(x['text'])}<small>{e(x['speaker'])} · open because {e(x['why'])}</small>", "Every client question got a reply in the meeting.")
            + "<h3>Risks and worries</h3>" + items(d["risks"], lambda x: f"{e(x['text'])}<small>{e(x['speaker'])}</small>", "No worry was raised in recognisable words.")
            + "</div></div></section>")
    trouble = ""
    if problems.items:
        trouble = ("<section class='card'><h2>Needs a look</h2><ul class='plain'>" + "".join(f"<li><b>{e(w)}</b>: {e(y)}</li>" for w, y in problems.items) + "</ul></section>")
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>Meeting debrief</title><style>{CSS}</style></head><body><div class='wash'></div><main><h1>Meeting debrief</h1>"
        f"<p class='lead'>{len(meetings)} client meeting{'' if len(meetings) == 1 else 's'} turned into notes, tasks, a follow-up email draft and a client record. Every item shows the time it was said.</p>"
        "<p class='note'>A person reviews every note before anything is sent, and the client must have agreed to the meeting being recorded.</p>"
        f"<div class='kpis'>{cards}</div>"
        f"<section class='card'><h2>Who is carrying what</h2><p class='sub'>Action items per person across these meetings. The hollow bar is work nobody has taken yet.</p>{workload(meetings)}</section>"
        f"{blocks}{trouble}"
        "<footer>Found by rules: cue phrases, speaker names and dates counted from the meeting date. Things said in unusual ways can be missed, so read the transcript when it matters. "
        "In the meeting map a filled circle is an action with an owner and a date, a hollow one is missing either.</footer></main></body></html>")


# ---------------------------------------------------------------- the run

def load_clients(problems):
    path, book = os.path.join(IN, "clients.csv"), {}
    if not os.path.isfile(path):
        problems.add("clients.csv", "the file is missing, so no follow-up email could be addressed")
        return book
    try:
        rows = read_rows(path)
    except (csv.Error, ValueError, OSError):
        problems.add("clients.csv", "the file could not be read as a table, so no follow-up email could be addressed")
        return book
    for n, row in enumerate(rows, 2):
        name = one_line(row.get("client"))
        if not name:
            problems.add(f"clients.csv row {n}", "no client name")
            continue
        book.setdefault(name.lower(), dict(client=name, contact=one_line(row.get("contact")), email=one_line(row.get("email")), owner=one_line(row.get("owner"))))
    return book


def main():
    if not os.path.isdir(FOLDER):
        stop("There is no transcripts folder to read: put the meeting transcripts as .txt files in a folder named transcripts.")
    names = sorted(n for n in os.listdir(FOLDER) if n.lower().endswith(".txt") and not n.startswith("."))
    if not names:
        stop("The transcripts folder has no .txt files in it.")
    os.makedirs(OUT, exist_ok=True)
    problems, meetings, used = Problems(), [], set()
    book = load_clients(problems)
    for name in names:
        try:
            mt = parse(name, read_text(os.path.join(FOLDER, name)).replace("\x00", ""))
            mt["found"] = debrief(mt)
        except ValueError as err:
            problems.add(name, str(err))
            continue
        except Exception as err:                              # one unreadable transcript must never stop the others
            problems.add(name, f"could not be read ({type(err).__name__})")
            continue
        base = slug(f"{mt['date'].isoformat()} {mt['title']}", "meeting")
        mt["slug"], n = base, 2
        while mt["slug"] in used:
            mt["slug"], n = f"{base}-{n}", n + 1
        used.add(mt["slug"])
        folder = os.path.join(OUT, mt["slug"])
        contact = book.get(mt["client"].lower())
        if not contact:
            why = f"'{mt['client']}' is not in clients.csv"
        elif not re.fullmatch(r"[^@\s<>,;:\"]+@[^@\s<>,;:\"]+\.[^@\s<>,;:\"]+", contact["email"]):
            why = f"the email address for '{mt['client']}' in clients.csv is missing or not valid"
        else:
            why = ""
        mt["mailed"] = not why
        mt["mail_note"] = f"Email draft ready for {contact['email']}" if not why else "No email drafted: " + why
        mail_path = os.path.join(folder, "follow-up.eml")
        if why:
            problems.add(name, f"notes were written but no follow-up email was drafted, because {why}")
            if os.path.exists(mail_path):
                os.remove(mail_path)                          # never leave an old draft next to notes it no longer matches
        else:
            os.makedirs(folder, exist_ok=True)
            with open(mail_path, "wb") as f:
                f.write(follow_up(mt, mt["found"], contact))
        write(os.path.join(folder, "notes.md"), notes_md(mt, mt["found"], mt["mail_note"]))
        write(os.path.join(folder, "tasks.csv"), tasks_csv(mt, mt["found"]))
        write(os.path.join(folder, "crm-note.json"), crm_note(mt, mt["found"], contact if not why else None, mt["mail_note"]))
        meetings.append(mt)
    problems.save()
    if not meetings:
        stop("No transcript could be read: see problems.txt for what each one is missing.")
    write(os.path.join(OUT, "follow-ups.ics"), calendar_file(meetings))
    write(os.path.join(OUT, "debrief.html"), page(meetings, problems))
    acts = [a for mt in meetings for a in mt["found"]["actions"]]
    loose = sum(1 for a in acts if a["status"] != "ok")
    asks = sum(len(mt["found"]["questions"]) for mt in meetings)
    drafts = sum(1 for mt in meetings if mt["mailed"])
    print(f"Read {len(meetings)} meetings: {len(acts)} action items ({loose} need an owner or a date), {asks} open client questions, {drafts} follow-up emails drafted.{problems.tail()}")


if __name__ == "__main__":
    main()
