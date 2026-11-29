"""End-to-end checks. Run:  python3 -m unittest discover tests"""
import json, os, shutil, subprocess, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
EXPECT = ["debrief.html", "follow-ups.ics", "2026-03-12-website-relaunch-kickoff/notes.md", "2026-03-12-website-relaunch-kickoff/tasks.csv", "2026-03-12-website-relaunch-kickoff/follow-up.eml", "2026-03-12-website-relaunch-kickoff/crm-note.json", "2026-03-09-spring-campaign-review/notes.md", "2026-03-09-spring-campaign-review/tasks.csv", "2026-03-09-spring-campaign-review/follow-up.eml", "2026-03-09-spring-campaign-review/crm-note.json", "2026-02-24-quarterly-account-review/notes.md", "2026-02-24-quarterly-account-review/tasks.csv", "2026-02-24-quarterly-account-review/follow-up.eml", "2026-02-24-quarterly-account-review/crm-note.json"]
BOM = b"\xef\xbb\xbf"


class ToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.inp, self.out = os.path.join(self.tmp, "in"), os.path.join(self.tmp, "out")
        shutil.copytree(os.path.join(ROOT, "sample"), self.inp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_tool(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), *args], capture_output=True, text=True,
                              env=dict(os.environ, AFK_INPUT=self.inp, AFK_OUT=self.out))

    def edit(self, name, change):
        p = os.path.join(self.inp, name)
        text = change(open(p, encoding="utf-8").read())
        open(p, "w", encoding="utf-8").write(text)

    def outside(self):
        """Files written anywhere in the temp folder other than the input and output folders."""
        return [n for n in os.listdir(self.tmp) if n not in ("in", "out")]

    def test_makes_every_output(self):
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in EXPECT:
            p = os.path.join(self.out, f)
            self.assertTrue(os.path.isfile(p), f + " was not made")
            self.assertGreater(os.path.getsize(p), 20, f + " is empty")

    def test_second_run_is_safe(self):
        self.assertEqual(self.run_tool().returncode, 0)
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_excel_export_with_hidden_marker(self):
        for d, _, names in os.walk(self.inp):
            for n in names:
                p = os.path.join(d, n)
                data = open(p, "rb").read()
                open(p, "wb").write(BOM + data.replace(b"\n", b"\r\n"))
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for f in EXPECT:
            self.assertTrue(os.path.isfile(os.path.join(self.out, f)), f + " was not made from an Excel-style file")

    def test_never_shows_a_wall_of_code(self):
        for d, _, names in os.walk(self.inp):                    # cut every input file in half
            for n in names:
                p = os.path.join(d, n)
                data = open(p, "rb").read()
                open(p, "wb").write(data[:len(data) // 2])
        r = self.run_tool()
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertEqual(self.outside(), [])

    def test_nothing_is_sent_without_a_mail_account(self):
        self.run_tool()
        env = {k: v for k, v in os.environ.items() if not k.startswith("SMTP_")}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "send.py")], capture_output=True, text=True, env=dict(env, AFK_OUT=self.out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("emails sent", r.stdout)

    def test_screen_runs_the_tool(self):
        import ui
        ui.reset()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), ui.make_handler({"title": "t", "tagline": "g", "steps": []}))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        try:
            self.assertIn(b"Run the automation", urllib.request.urlopen(base + "/").read())
            self.assertTrue(json.load(urllib.request.urlopen(base + "/api/state"))["inputs"])
            res = json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/run", data=b"{}", method="POST")))
            self.assertTrue(res["ok"], res["log"])
            made = [x["path"] for x in res["files"]]
            for f in EXPECT:
                self.assertIn(f, made)
            with self.assertRaises(urllib.error.HTTPError):                 # the screen only serves its own results
                urllib.request.urlopen(base + "/out/%2e%2e/%2e%2e/run.py")
            with self.assertRaises(urllib.error.HTTPError):                 # another website may not press Run
                urllib.request.urlopen(urllib.request.Request(base + "/api/run", data=b"{}", method="POST", headers={"Origin": "https://evil.example"}))
        finally:
            srv.shutdown()
            srv.server_close()
            shutil.rmtree(os.path.join(ROOT, "work"), ignore_errors=True)

    M1, M2, M3 = "2026-03-12-website-relaunch-kickoff", "2026-03-09-spring-campaign-review", "2026-02-24-quarterly-account-review"

    def tasks(self, meeting):
        import csv
        with open(os.path.join(self.out, meeting, "tasks.csv"), encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def read(self, *parts):
        return open(os.path.join(self.out, *parts), encoding="utf-8").read()

    def due(self, meeting):
        return {(r["owner"], r["task"]): (r["due"], r["said_as"]) for r in self.tasks(meeting)}

    def test_planted_actions_have_the_right_owner_and_date(self):
        r = self.run_tool()
        self.assertIn("Read 3 meetings: 28 action items (10 need an owner or a date), 7 open client questions, 3 follow-up emails drafted.", r.stdout)
        thu = self.due(self.M1)                                                  # the meeting was on Thursday 12 March 2026
        self.assertEqual(len(thu), 10)
        self.assertEqual(thu[("Omar Reyes", "Send the revised sitemap")], ("2026-03-13", "by Friday"))
        self.assertEqual(thu[("Dana Whitlock", "Draft the content plan")], ("2026-03-17", "by next Tuesday"))
        self.assertEqual(thu[("Priya Nair", "Confirm the list of clinics and managers")], ("2026-03-31", "by end of month"))
        self.assertEqual(thu[("Priya Nair", "Send the logo files and brand colours")], ("2026-03-13", "tomorrow"))
        self.assertEqual(thu[("Omar Reyes", "Set up the staging site")], ("2026-03-27", "by 27 March"))
        self.assertEqual(thu[("", "Book the photographer")], ("2026-03-26", "within two weeks"))
        mon = self.due(self.M2)                                                  # Monday 9 March 2026
        self.assertEqual(mon[("Lena Fischer", "Send the edited product video")], ("2026-03-11", "by Wednesday"))
        self.assertEqual(mon[("Lena Fischer", "Share the full ad report")], ("2026-03-13", "by end of the week"))
        self.assertEqual(mon[("Omar Reyes", "Book the studio crew")], ("2026-03-17", "for next Tuesday"))    # next week's Tuesday, not tomorrow
        self.assertEqual(mon[("Grace Lindqvist", "Send us the updated store list")], ("2026-03-19", "within 10 days"))
        self.assertEqual(mon[("Omar Reyes", "Email the revised budget sheet")], ("2026-03-10", "tomorrow"))
        tue = self.due(self.M3)                                                  # Tuesday 24 February 2026
        self.assertEqual(tue[("Dana Whitlock", "Send the renewal proposal")], ("2026-02-28", "by end of month"))
        self.assertEqual(tue[("Lena Fischer", "Prepare the video script")], ("2026-03-03", "by Tuesday"))    # said on a Tuesday: the next one
        self.assertEqual(tue[("Paulo Mendes", "Share the depot photos")], ("2026-03-06", "next Friday"))
        self.assertEqual(tue[("Ingrid Solberg", "Review the case study draft")], ("2026-03-17", "in three weeks"))
        self.assertEqual(tue[("Dana Whitlock", "Invoice the first half of the campaign")], ("2026-03-05", "by the 5th"))
        self.assertEqual(tue[("", "Renew the stock image licence")], ("2026-03-31", "by end of next month"))

    def test_date_phrases_at_awkward_moments(self):
        from datetime import date
        import run
        day = lambda words, y, m, d: run.resolve(words, date(y, m, d))[0].isoformat()
        self.assertEqual(day("by Friday", 2026, 3, 13), "2026-03-20")            # said on a Friday: a week later
        self.assertEqual(day("by end of the week", 2026, 3, 14), "2026-03-20")   # said on a Saturday
        self.assertEqual(day("by end of month", 2028, 2, 10), "2028-02-29")      # leap year
        self.assertEqual(day("in 1 month", 2026, 1, 31), "2026-02-28")           # no 31 February
        self.assertEqual(day("next Monday", 2026, 3, 15), "2026-03-16")          # said on a Sunday
        self.assertEqual(day("by 5 January", 2026, 12, 20), "2027-01-05")        # rolls into the next year
        self.assertEqual(day("on March 20th", 2026, 3, 9), "2026-03-20")
        self.assertEqual(day("by the 31st", 2026, 2, 10), "2026-03-31")          # February has no 31st
        self.assertIsNone(run.resolve("send the report when it is ready", date(2026, 3, 9)))
        self.assertIsNone(run.resolve("by 31 February", date(2026, 1, 9)))

    def test_action_with_no_owner_or_date_is_marked_not_dropped(self):
        self.run_tool()
        rows = {r["task"]: r for r in self.tasks(self.M1)}
        self.assertEqual((rows["Book the photographer"]["owner"], rows["Book the photographer"]["status"]), ("", "needs an owner"))
        self.assertEqual(rows["Update the brand guidelines before design starts"]["status"], "needs an owner, needs a date")
        self.assertEqual((rows["Chase the clinic managers for their forms"]["owner"], rows["Chase the clinic managers for their forms"]["status"]), ("Marcus Hale", "needs a date"))
        self.assertIn("NEEDS AN OWNER: Book the photographer", self.read(self.M1, "notes.md"))
        page = self.read("debrief.html")
        self.assertIn("Needs an owner</span>", page)
        self.assertIn("Needs a date</span>", page)
        self.assertIn("Owner to be agreed: Book the photographer", self.read(self.M1, "follow-up.eml"))

    def test_transcript_with_no_header_is_listed_in_problems(self):
        open(os.path.join(self.inp, "transcripts", "no-header.txt"), "w", encoding="utf-8").write("[00:00:05] Dana: I'll send the quote by Friday.\n[00:00:12] Sam: Thanks.\n")
        open(os.path.join(self.inp, "transcripts", "bad-date.txt"), "w", encoding="utf-8").write("Meeting: Catch-up\nDate: sometime soon\nClient: Quillon Logistics\n\n[00:00:05] Dana: Hello.\n")
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Read 3 meetings", r.stdout)
        problems = self.read("problems.txt")
        self.assertIn("no-header.txt: no header", problems)
        self.assertIn("bad-date.txt: meeting date 'sometime soon' is not a date", problems)
        self.assertIn("no-header.txt", self.read("debrief.html"))

    def test_client_missing_from_the_list_gets_notes_but_no_email(self):
        self.assertEqual(self.run_tool().returncode, 0)                           # first run leaves a draft behind
        self.edit("clients.csv", lambda t: "\n".join(l for l in t.split("\n") if not l.startswith("Quillon")))
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 follow-up emails drafted", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.out, self.M3, "notes.md")))
        self.assertEqual(len(self.tasks(self.M3)), 9)
        self.assertFalse(os.path.exists(os.path.join(self.out, self.M3, "follow-up.eml")))
        self.assertIn("no follow-up email was drafted, because 'Quillon Logistics' is not in clients.csv", self.read("problems.txt"))
        self.assertIn("No email drafted", self.read(self.M3, "notes.md"))
        self.assertIn("No email drafted: &#x27;Quillon Logistics&#x27; is not in clients.csv", self.read("debrief.html"))

    def test_follow_up_goes_to_the_right_contact(self):
        from email import message_from_bytes, policy
        self.edit("clients.csv", lambda t: t.replace("Bexhill Outdoor Co,", "  bexhill outdoor co ,"))     # typed differently in the list
        self.run_tool()
        want = {self.M1: ("priya.nair@example.com", "Hi Priya,"), self.M2: ("tom.achebe@example.com", "Hi Tom,"), self.M3: ("ingrid.solberg@example.com", "Hi Ingrid,")}
        for meeting, (address, hello) in want.items():
            mail = message_from_bytes(open(os.path.join(self.out, meeting, "follow-up.eml"), "rb").read(), policy=policy.default)
            body = mail.get_content()
            self.assertIn(address, mail["To"])
            self.assertNotIn("\n", mail["Subject"])
            self.assertIn(hello, body)
            self.assertIn("Who does what, by when", body)
        first = message_from_bytes(open(os.path.join(self.out, self.M1, "follow-up.eml"), "rb").read(), policy=policy.default).get_content()
        self.assertIn("Omar Reyes: Send the revised sitemap (by Fri 13 March 2026)", first)

    def test_timestamps_in_the_notes_match_the_transcript(self):
        import re
        self.run_tool()
        sources = {self.M1: "2026-03-12-larkfield-kickoff.txt", self.M2: "2026-03-09-bexhill-campaign-review.txt", self.M3: "2026-02-24-quillon-quarterly-review.txt"}
        for meeting, name in sources.items():
            lines = {}
            for l in open(os.path.join(self.inp, "transcripts", name), encoding="utf-8"):
                m = re.match(r"\[(\d\d:\d\d:\d\d)\] (.*)", l.strip())
                if m:
                    lines[m.group(1)] = m.group(2)
            for row in self.tasks(meeting):
                self.assertIn(row["quote"], lines[row["timestamp"]])
            stamps = re.findall(r"^- \[(\d\d:\d\d:\d\d)\]", self.read(meeting, "notes.md"), re.M)
            self.assertGreater(len(stamps), 20)
            self.assertTrue(all(s in lines for s in stamps))
            note = json.loads(self.read(meeting, "crm-note.json"))
            for q in note["open_questions"] + note["decisions"] + note["risks"]:
                self.assertIn(q["text"], lines[q["time"]])

    def test_decisions_numbers_and_open_questions(self):
        self.run_tool()
        note = json.loads(self.read(self.M1, "crm-note.json"))
        self.assertEqual([d["time"] for d in note["decisions"]], ["00:02:33", "00:04:28", "00:08:01"])
        self.assertEqual([n["figures"] for n in note["agreed_numbers"]], [["40 pages"], ["£36,000", "£450 a month"], ["Mon 18 May 2026"]])
        self.assertEqual([q["time"] for q in note["open_questions"]], ["00:02:45", "00:10:45", "00:11:40"])     # answered questions are left out
        self.assertEqual(len(note["summary"]), 5)
        self.assertEqual(len(note["risks"]), 3)
        self.assertEqual(note["email"], "priya.nair@example.com")

    def test_calendar_has_one_event_per_dated_action(self):
        self.run_tool()
        cal = open(os.path.join(self.out, "follow-ups.ics"), encoding="utf-8", newline="").read()
        dated = sum(1 for m in (self.M1, self.M2, self.M3) for r in self.tasks(m) if r["due"])
        self.assertEqual(dated, 21)
        self.assertEqual(cal.count("BEGIN:VEVENT"), dated)
        self.assertIn("DTSTART;VALUE=DATE:20260317", cal)
        self.assertTrue(all(len(l.encode("utf-8")) <= 75 for l in cal.split("\r\n")))

    def test_html_in_a_transcript_is_shown_as_text(self):
        self.edit("transcripts/2026-03-12-larkfield-kickoff.txt", lambda t: t.replace("Website relaunch kickoff", "Kickoff <script>alert(1)</script>")
                  .replace("send the revised sitemap", "send the <b>revised</b> sitemap"))
        self.assertEqual(self.run_tool().returncode, 0)
        page = self.read("debrief.html")
        self.assertNotIn("<script", page)
        self.assertNotIn("<b>revised", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertEqual([n for n in os.listdir(self.out) if "script" in n and "<" in n], [])

    def test_report_is_one_file_with_no_scripts(self):
        self.run_tool()
        page = self.read("debrief.html")
        for banned in ("<script", "http://", "https://", "<img", "@import", "url("):
            self.assertNotIn(banned, page)
        self.assertEqual(page.count("A person reviews every note before anything is sent"), 1)
        self.assertEqual(page.count("agreed to the meeting being recorded"), 1)
        self.assertIn("<svg", page)

if __name__ == "__main__":
    unittest.main()
