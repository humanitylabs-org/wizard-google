"""Contract 1.10 (wizard-calendar#111): repeats written from Calendar: recurrence on create, on a single event and on
the whole series (scope series), checked part by part."""
import unittest

import mailcal


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, params=None, body=None):
        self.calls.append((method, url, params, body))
        if method == 'GET':
            return {'id': 'wk_20261102T030000Z', 'recurringEventId': 'wk', 'start': {'dateTime': '2026-11-02T10:00:00+07:00'},
                    'end': {'dateTime': '2026-11-02T11:00:00+07:00'}} if url.endswith('wk_20261102T030000Z') else \
                {'id': 'wk', 'recurrence': ['RRULE:FREQ=WEEKLY'], 'start': {'dateTime': '2026-11-02T10:00:00+07:00'},
                 'end': {'dateTime': '2026-11-02T11:00:00+07:00'}}
        return {'id': 'wk', 'summary': 'x', 'recurrence': (body or {}).get('recurrence'),
                'start': {'dateTime': '2026-11-02T10:00:00+07:00'}, 'end': {'dateTime': '2026-11-02T11:00:00+07:00'}}


EVENT = {'title': 'Gym', 'start': '2026-11-02T10:00:00+07:00', 'end': '2026-11-02T11:00:00+07:00'}


class Recurrence(unittest.TestCase):
    def test_create_weekly_and_custom(self):
        call = Recorder()
        mailcal.calendar_create_event(call, dict(EVENT, recurrence=['RRULE:FREQ=WEEKLY']))
        mailcal.calendar_create_event(call, dict(EVENT, recurrence=['RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;UNTIL=20270131']))
        mailcal.calendar_create_event(call, dict(EVENT, recurrence=['RRULE:FREQ=MONTHLY;BYDAY=2TU;COUNT=10']))
        self.assertEqual([c[3]['recurrence'] for c in call.calls],
                         [['RRULE:FREQ=WEEKLY'], ['RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;UNTIL=20270131'],
                          ['RRULE:FREQ=MONTHLY;BYDAY=2TU;COUNT=10']])

    def test_change_the_series_rule_from_one_repeat(self):
        call = Recorder()
        out = mailcal.calendar_update_event(call, {'id': 'wk_20261102T030000Z', 'scope': 'series',
                                                   'recurrence': ['RRULE:FREQ=DAILY;UNTIL=20261231']})
        patch = [c for c in call.calls if c[0] == 'PATCH']
        self.assertEqual(len(patch), 1)
        self.assertTrue(patch[0][1].endswith('/events/wk'))
        self.assertEqual(patch[0][3]['recurrence'], ['RRULE:FREQ=DAILY;UNTIL=20261231'])
        self.assertNotIn('start', patch[0][3], 'a rule change alone leaves the times')
        self.assertEqual(out['scope'], 'series')
        mailcal.calendar_update_event(call, {'id': 'wk', 'scope': 'series', 'recurrence': []})
        self.assertEqual(call.calls[-1][3]['recurrence'], [])

    def test_a_single_event_starts_repeating(self):
        call = Recorder()
        mailcal.calendar_update_event(call, {'id': 'one', 'recurrence': ['RRULE:FREQ=YEARLY']})
        self.assertEqual(call.calls[-1][3]['recurrence'], ['RRULE:FREQ=YEARLY'])

    def test_bad_rules_refused_before_any_call(self):
        call = Recorder()
        for bad in (['FREQ=WEEKLY'], ['RRULE:FREQ=HOURLY'], ['RRULE:FREQ=WEEKLY;COUNT=3;UNTIL=20270101'], ['RRULE:FREQ=WEEKLY;BYDAY=XX'],
                    ['RRULE:FREQ=WEEKLY;INTERVAL=0'], ['RRULE:FREQ=WEEKLY;UNTIL=2027'], ['RRULE:FREQ=WEEKLY;X-FOO=1'],
                    ['RRULE:FREQ=WEEKLY', 'RRULE:FREQ=DAILY'], 'RRULE:FREQ=WEEKLY', ['RRULE:FREQ=WEEKLY;FREQ=DAILY'],
                    ['RRULE:FREQ=WEEKLY;BYDAY=9MO'], ['RRULE:' + 'FREQ=WEEKLY;' * 40]):
            with self.assertRaises(mailcal.BadArgs, msg=bad):
                mailcal.calendar_create_event(call, dict(EVENT, recurrence=bad))
        self.assertEqual(call.calls, [])

    def test_tools_and_status_name_it(self):
        schemas = {name: schema for name, _, _, schema in mailcal.SCHEMAS}
        for tool in ('calendar_create_event', 'calendar_update_event'):
            self.assertIn('recurrence', schemas[tool]['properties'])
        self.assertIn('recurrence', mailcal.FEATURES)


if __name__ == '__main__':
    unittest.main()
