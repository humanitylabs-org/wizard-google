"""Contract 1.11 (wizard-calendar#111 part 4): a whole series moves to another day (its weekdays move along), and an
all-day series moves by whole days."""
import unittest

import mailcal


class Recorder:
    def __init__(self, master):
        self.master, self.calls = master, []

    def __call__(self, method, url, params=None, body=None):
        self.calls.append((method, url, params, body))
        if method == 'GET':
            return dict(self.master)
        return {**self.master, **(body or {})}


TIMED = {'id': 'wk', 'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20270131T165900Z', 'EXDATE;TZID=Asia/Bangkok:20261109T100000'],
         'start': {'dateTime': '2026-11-02T10:00:00+07:00', 'timeZone': 'Asia/Bangkok'},
         'end': {'dateTime': '2026-11-02T11:00:00+07:00', 'timeZone': 'Asia/Bangkok'}}
ALLDAY = {'id': 'ad', 'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE'], 'start': {'date': '2026-11-02'}, 'end': {'date': '2026-11-03'}}


class SeriesDay(unittest.TestCase):
    def test_monday_series_to_tuesday(self):
        call = Recorder(TIMED)
        mailcal.calendar_update_event(call, {'id': 'wk', 'scope': 'series', 'shift_start_minutes': 1440, 'shift_end_minutes': 1440})
        body = call.calls[-1][3]
        self.assertEqual(body['start'], {'dateTime': '2026-11-03T10:00:00+07:00', 'timeZone': 'Asia/Bangkok'})
        self.assertEqual(body['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20270131T165900Z', 'EXDATE;TZID=Asia/Bangkok:20261109T100000'])

    def test_a_late_move_past_midnight_and_back_to_sunday(self):
        call = Recorder(TIMED)
        mailcal.calendar_update_event(call, {'id': 'wk', 'scope': 'series', 'shift_start_minutes': -660, 'shift_end_minutes': -660})
        self.assertEqual(call.calls[-1][3]['recurrence'][0], 'RRULE:FREQ=WEEKLY;BYDAY=SU;UNTIL=20270131T165900Z')

    def test_same_day_keeps_the_rule(self):
        call = Recorder(TIMED)
        mailcal.calendar_update_event(call, {'id': 'wk', 'scope': 'series', 'shift_start_minutes': 60, 'shift_end_minutes': 60})
        self.assertNotIn('recurrence', call.calls[-1][3])

    def test_all_day_series_moves_by_days(self):
        call = Recorder(ALLDAY)
        mailcal.calendar_update_event(call, {'id': 'ad', 'scope': 'series', 'shift_start_minutes': 1440, 'shift_end_minutes': 1440})
        body = call.calls[-1][3]
        self.assertEqual((body['start'], body['end'], body['recurrence']), ({'date': '2026-11-03'}, {'date': '2026-11-04'}, ['RRULE:FREQ=WEEKLY;BYDAY=TU,TH']))
        with self.assertRaises(mailcal.BadArgs):
            mailcal.calendar_update_event(Recorder(ALLDAY), {'id': 'ad', 'scope': 'series', 'shift_start_minutes': 90, 'shift_end_minutes': 90})

    def test_month_weekday_rules_refuse_a_day_move(self):
        for rule in ('RRULE:FREQ=MONTHLY;BYDAY=2TU', 'RRULE:FREQ=MONTHLY;BYMONTHDAY=2'):
            with self.assertRaises(mailcal.BadArgs, msg=rule):
                mailcal.calendar_update_event(Recorder({**TIMED, 'recurrence': [rule]}), {'id': 'wk', 'scope': 'series', 'shift_start_minutes': 1440, 'shift_end_minutes': 1440})

    def test_feature_listed(self):
        self.assertIn('series_move_day', mailcal.FEATURES)


if __name__ == '__main__':
    unittest.main()
