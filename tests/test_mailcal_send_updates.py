"""Contract 1.8 (wizard-calendar#111): send_updates picks whether guests get mail about a change (all, the default, or none)."""
import unittest

import mailcal

BASE = f'{mailcal.CALENDAR}/calendars/primary/events'


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, params=None, body=None):
        self.calls.append((method, url, params, body))
        if method == 'GET':
            return {'id': 'wk', 'recurrence': ['RRULE:FREQ=WEEKLY'], 'start': {'dateTime': '2026-11-02T10:00:00+07:00'},
                    'end': {'dateTime': '2026-11-02T11:00:00+07:00'}}
        return {'id': url.rsplit('/', 1)[-1], 'summary': 'x', 'start': {'dateTime': '2026-11-02T10:00:00+07:00'},
                'end': {'dateTime': '2026-11-02T11:00:00+07:00'}}


EVENT = {'title': 'Plan', 'start': '2026-11-02T10:00:00+07:00', 'end': '2026-11-02T11:00:00+07:00', 'attendees': ['bob@example.com']}


class SendUpdates(unittest.TestCase):
    def test_default_still_tells_guests(self):
        call = Recorder()
        mailcal.calendar_create_event(call, dict(EVENT))
        mailcal.calendar_update_event(call, {'id': 'one', 'title': 'New'})
        mailcal.calendar_delete_event(call, {'id': 'one'})
        self.assertEqual([c[2] for c in call.calls], [{'sendUpdates': 'all'}] * 3)

    def test_none_sends_no_mail_on_create_update_series_and_delete(self):
        call = Recorder()
        mailcal.calendar_create_event(call, dict(EVENT, send_updates='none'))
        mailcal.calendar_update_event(call, {'id': 'one', 'attendees': ['bob@example.com', 'zed@example.com'], 'send_updates': 'none'})
        mailcal.calendar_update_event(call, {'id': 'wk', 'scope': 'series', 'shift_start_minutes': 30, 'shift_end_minutes': 30, 'send_updates': 'none'})
        mailcal.calendar_delete_event(call, {'id': 'one', 'send_updates': 'none'})
        writes = [c for c in call.calls if c[0] != 'GET']
        self.assertEqual([(c[0], c[2]) for c in writes], [('POST', {'sendUpdates': 'none'}), ('PATCH', {'sendUpdates': 'none'}),
                                                           ('PATCH', {'sendUpdates': 'none'}), ('DELETE', {'sendUpdates': 'none'})])
        self.assertEqual(writes[1][3]['attendees'], [{'email': 'bob@example.com'}, {'email': 'zed@example.com'}])

    def test_unknown_choice_is_refused_before_any_call(self):
        call = Recorder()
        for fn, args in ((mailcal.calendar_create_event, dict(EVENT, send_updates='some')),
                         (mailcal.calendar_update_event, {'id': 'one', 'title': 'x', 'send_updates': True}),
                         (mailcal.calendar_delete_event, {'id': 'one', 'send_updates': 'externalOnly'})):
            with self.assertRaises(mailcal.BadArgs):
                fn(call, args)
        self.assertEqual(call.calls, [])

    def test_tools_and_status_name_the_choice(self):
        schemas = {name: schema for name, _, _, schema in mailcal.SCHEMAS}
        for tool in ('calendar_create_event', 'calendar_update_event', 'calendar_delete_event'):
            self.assertEqual(schemas[tool]['properties']['send_updates']['enum'], ['all', 'none'])
        self.assertIn('send_updates', mailcal.FEATURES)


if __name__ == '__main__':
    unittest.main()
