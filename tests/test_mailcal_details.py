"""Contract 1.9 (wizard-calendar#111): colour, Busy / Free, visibility, an event's own reminders and a Google Meet link."""
import unittest

import mailcal


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, params=None, body=None):
        self.calls.append((method, url, params, body))
        return {'id': 'e1', 'summary': 'x', 'colorId': '11', 'transparency': 'transparent', 'visibility': 'confidential',
                'hangoutsLink': None, 'hangoutLink': 'https://meet.google.com/abc-defg-hij',
                'start': {'dateTime': '2026-11-02T10:00:00+07:00'}, 'end': {'dateTime': '2026-11-02T11:00:00+07:00'},
                'reminders': {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': 30}]}}


EVENT = {'title': 'Plan', 'start': '2026-11-02T10:00:00+07:00', 'end': '2026-11-02T11:00:00+07:00'}


class Details(unittest.TestCase):
    def test_create_with_every_detail(self):
        call = Recorder()
        out = mailcal.calendar_create_event(call, dict(EVENT, color='11', busy=False, visibility='private',
                                                       reminders=[1440, 30, 30], add_meet=True))
        method, _, params, body = call.calls[0]
        self.assertEqual(method, 'POST')
        self.assertEqual(params, {'sendUpdates': 'all', 'conferenceDataVersion': 1})
        self.assertEqual(body['colorId'], '11')
        self.assertEqual(body['transparency'], 'transparent')
        self.assertEqual(body['visibility'], 'private')
        self.assertEqual(body['reminders'], {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': 30},
                                                                                {'method': 'popup', 'minutes': 1440}]})
        self.assertEqual(body['conferenceData']['createRequest']['conferenceSolutionKey'], {'type': 'hangoutsMeet'})
        self.assertTrue(body['conferenceData']['createRequest']['requestId'])
        event = out['event']
        self.assertEqual((event['color'], event['busy'], event['visibility'], event['online_meeting'], event['reminders']),
                         ('11', False, 'private', 'https://meet.google.com/abc-defg-hij', [30]))

    def test_update_only_what_is_given(self):
        call = Recorder()
        mailcal.calendar_update_event(call, {'id': 'e1', 'reminders': []})
        self.assertEqual(call.calls[0][2], {'sendUpdates': 'all'})
        self.assertEqual(call.calls[0][3]['reminders'], {'useDefault': False, 'overrides': []})
        self.assertNotIn('colorId', call.calls[0][3])
        mailcal.calendar_update_event(call, {'id': 'e1', 'color': '', 'reminders': 'default', 'busy': True})
        body = call.calls[1][3]
        self.assertEqual((body['colorId'], body['reminders'], body['transparency']), (None, {'useDefault': True}, 'opaque'))

    def test_plain_event_reads_defaults(self):
        event = mailcal._event({'id': 'p', 'start': {'date': '2026-11-02'}, 'end': {'date': '2026-11-03'}}, 'primary')
        self.assertEqual((event['color'], event['busy'], event['visibility']), ('', True, 'default'))

    def test_bad_values_refused_before_any_call(self):
        call = Recorder()
        for bad in ({'color': '12'}, {'color': 3}, {'busy': 'yes'}, {'visibility': 'confidential'},
                    {'reminders': [1, 2, 3, 4, 5, 6]}, {'reminders': [-5]}, {'reminders': [True]}, {'reminders': 'off'},
                    {'add_meet': 'yes'}):
            with self.assertRaises(mailcal.BadArgs, msg=bad):
                mailcal.calendar_update_event(call, {'id': 'e1', **bad})
        self.assertEqual(call.calls, [])

    def test_end_in_another_zone(self):
        call = Recorder()
        mailcal.calendar_create_event(call, {'title': 'Flight', 'start': '2026-11-02T10:00', 'end': '2026-11-02T17:30',
                                             'time_zone': 'Asia/Bangkok', 'end_time_zone': 'Asia/Tokyo'})
        body = call.calls[0][3]
        self.assertEqual(body['start'], {'dateTime': '2026-11-02T10:00:00', 'timeZone': 'Asia/Bangkok'})
        self.assertEqual(body['end'], {'dateTime': '2026-11-02T17:30:00', 'timeZone': 'Asia/Tokyo'})
        mailcal.calendar_update_event(call, {'id': 'e1', 'end': '2026-11-02T18:00', 'time_zone': 'Asia/Bangkok'})
        self.assertEqual(call.calls[1][3]['end'], {'dateTime': '2026-11-02T18:00:00', 'timeZone': 'Asia/Bangkok'})
        with self.assertRaises(mailcal.BadArgs):
            mailcal.calendar_update_event(call, {'id': 'e1', 'end': '2026-11-02T18:00', 'end_time_zone': 'Asia/Tokyo; rm'})

    def test_tools_and_status_name_them(self):
        schemas = {name: schema for name, _, _, schema in mailcal.SCHEMAS}
        for tool in ('calendar_create_event', 'calendar_update_event'):
            for key in ('color', 'busy', 'visibility', 'reminders', 'add_meet'):
                self.assertIn(key, schemas[tool]['properties'])
        for feature in ('color', 'busy', 'visibility', 'reminders', 'meet', 'end_time_zone'):
            self.assertIn(feature, mailcal.FEATURES)


if __name__ == '__main__':
    unittest.main()
