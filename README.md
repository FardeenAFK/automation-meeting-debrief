# Meeting debrief

Turns a client-meeting transcript into the notes, the task list, the follow-up email and the client record.

![The tool running on its sample data](docs/demo.gif)

## Why this is useful

**Who it is for.** Advisers, account managers, agencies and anyone whose client meetings end with promises.

**What goes wrong by hand.** The person leading the meeting is also trying to take notes. Afterwards the write-up, the task list and the follow-up email take another half hour, so they are done late or not at all, and the promise made in minute forty is forgotten.

**What changes.** The transcript becomes notes with timestamps, a task list with an owner and a date for each item, a follow-up email draft for the client, and a record for the client file. Tasks with no owner or no date are called out instead of quietly dropped. A person reviews everything before it is sent.

Morgan Stanley rolled a tool like this out to about 15,000 advisers; its wealth division holds about a million client calls a year. That figure is theirs, from what they have published, not a promise about your business.

![Three jobs done by hand become outputs made automatically](docs/how-it-works.svg)

## Try it in one minute

```bash
python3 app.py
```

Your browser opens a page with the sample data on the left. Change anything, press **Run the automation**, and the files it makes appear on the right. Nothing leaves your computer.

Or run it in the terminal with `python3 run.py`. It needs Python 3.9 or newer and nothing else. It reads `sample/` and writes to `out/`.

## What you get

- `out/debrief.html`: one report page with the headline numbers (meetings read, action items, items with no owner or no date, open client questions), a chart of who is carrying what, and a card per meeting with its summary, action items, decisions, agreed numbers, open questions and worries, each with the time it was said
- `out/<meeting>/notes.md`: the notes for one meeting: a five-line summary, decisions, action items, open client questions, numbers agreed and risks, every line with its timestamp
- `out/<meeting>/tasks.csv`: one row per action item with owner, task, due date, the words the date was said in, and a status of `ok`, `needs an owner` or `needs a date`
- `out/<meeting>/follow-up.eml`: an email draft to the client contact listing the decisions, who does what by when, and the questions still open (never sent by this tool)
- `out/<meeting>/crm-note.json`: the same facts as a structured record for the client file
- `out/follow-ups.ics`: a calendar file with one entry per action item that has a date
- `out/problems.txt`: only when needed, the transcripts that could not be read and the meetings that got no email, with the reason

## When the data is messy

- "By Friday", "next Tuesday", "end of month", "in two weeks", "tomorrow" and "by the 5th" are turned into real dates counted from the meeting date, and the words used are kept next to the date.
- A task nobody took, or one with no deadline, is kept and marked "needs an owner" or "needs a date"; it is never dropped.
- A transcript with no header (Date and Client) is listed in `out/problems.txt` with the reason; the other meetings are still written up.
- A client missing from `clients.csv` still gets notes, tasks and a client record, but no email draft, and the reason is given.
- Every note keeps the timestamp of the line it came from, so it can be checked against the transcript.
- The meeting date can be typed as `2026-03-12`, `24/02/2026` or `9 March 2026`, and HTML in a transcript is shown as plain text in the report.

## Sending the emails

Emails are saved as drafts (`.eml` files you can open in any mail app). `python3 send.py --dry-run` lists what would be sent. To send from your own mail account, set `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS` and `SMTP_FROM` (see the top of `send.py`) and run `python3 send.py`. Without those, nothing is ever sent.

## Check that it works

```bash
python3 -m unittest discover tests
```

## To use it for real

Put your own transcripts in `sample/transcripts/` with the same four header lines (Meeting, Date, Client, Attendees) and lines that start with a timestamp and a speaker name, and list each client's contact in `sample/clients.csv`. Only use it on meetings the client agreed to have recorded. Read every note against its timestamp before you send the email or save the record.

## Where the idea comes from

This is my own working build of the kind of automation Morgan Stanley described publicly for its Debrief tool, which takes notes in client meetings with the client's consent, drafts the follow-up and saves it to the client record. [Read their announcement](https://www.morganstanley.com/press-releases/ai-at-morgan-stanley-debrief-launch).

I did not build their system and have not worked with them. The sample meetings here are made up. This build works by rules, not by a language model, so it finds what is said in recognisable ways and can miss the rest.

More automations: [afk-automations](https://github.com/FardeenAFK/afk-automations)
