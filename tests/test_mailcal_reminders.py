"""Contract 1.7: listed events carry `reminders`, the minutes before the start for a pop-up (humanitylabs-org/wizard-os#1198)."""
import unittest

import mailcal


def listing(items, defaults=None):
    def call(method, url, params=None, body=None):
        assert method == 'GET' and url.endswith('/calendars/primary/events'), (method, url)
        out = {'items': items}
        if defaults is not None:
            out['defaultReminders'] = defaults
        return out
    return call


def ev(eid, reminders=None):
    item = {'id': eid, 'summary': eid, 'start': {'dateTime': '2026-12-01T10:00:00Z'}, 'end': {'dateTime': '2026-12-01T11:00:00Z'}}
    if reminders is not None:
        item['reminders'] = reminders
    return item


class Reminders(unittest.TestCase):
    def test_own_default_off_and_unknown(self):
        items = [ev('own', {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': 30}, {'method': 'email', 'minutes': 1440},
                                                               {'method': 'popup', 'minutes': 5}]}),
                 ev('dflt', {'useDefault': True}),
                 ev('off', {'useDefault': False}),
                 ev('none')]
        got = mailcal.calendar_list_events(listing(items, [{'method': 'popup', 'minutes': 10}]), {})
        by = {e['id']: e['reminders'] for e in got['events']}
        self.assertEqual(by, {'own': [5, 30], 'dflt': [10], 'off': [], 'none': None})

    def test_default_without_calendar_defaults_is_unknown(self):
        got = mailcal.calendar_list_events(listing([ev('dflt', {'useDefault': True})]), {})
        self.assertIsNone(got['events'][0]['reminders'])

    def test_bad_values_are_dropped(self):
        items = [ev('x', {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': -5}, {'method': 'popup', 'minutes': '9'},
                                                             {'method': 'popup', 'minutes': 99999}, {'method': 'popup', 'minutes': 0}]})]
        self.assertEqual(mailcal.calendar_list_events(listing(items), {})['events'][0]['reminders'], [0])


if __name__ == '__main__':
    unittest.main()
