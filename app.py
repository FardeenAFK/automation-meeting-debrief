"""Open this automation on a local screen:  python3 app.py"""
from ui import serve

serve('Meeting debrief', 'Turns a client-meeting transcript into the notes, the task list, the follow-up email and the client record.', ['Read each transcript', 'Find decisions, tasks and dates', 'Write notes, email and record'])
