"""work-item: one CLI over every tracker the work method runs on.

Skills and hooks call its verbs and never name a tracker; each backend maps the
verbs onto one tracker and says what it does instead where it cannot. See
docs/method.md for the method and docs/mappings/ for each backend.
"""
