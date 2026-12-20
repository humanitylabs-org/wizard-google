"""Contract 1.12 (wizard-calendar#111 part 3): "This and following" on one repeat splits its series there (update and
delete), so the earlier repeats stay as they were."""
import copy
import datetime
import unittest

import mailcal

BASE = f'{mailcal.CALENDAR}/calendars/primary/events'
DAYS = ('MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU')


class FakeCalendar:
    """Google Calendar's series storage: a master with one RRULE (FREQ=DAILY/WEEKLY, BYDAY, COUNT or UNTIL), expanded
    into instances `<master>_<YYYYMMDD>` that carry originalStartTime, like Google's events.instances."""

    def __init__(self, *masters):
        self.items = {m['id']: copy.deepcopy(m) for m in masters}
        self.calls, self.fail_patch, self.n = [], False, 0

    def expand(self, master):
        rule = dict(p.split('=', 1) for p in master['recurrence'][0][6:].split(';'))
        start = master['start']
        all_day = 'date' in start
        first = datetime.date.fromisoformat(start['date']) if all_day else datetime.datetime.fromisoformat(start['dateTime'])
        days = rule.get('BYDAY', '').split(',') if rule.get('BYDAY') else None
        out, d = [], first
        until = rule.get('UNTIL')
        while len(out) < int(rule.get('COUNT', 999)) and len(out) < 60:
            day = d if all_day else d.date()
            if until:
                limit = datetime.date(int(until[:4]), int(until[4:6]), int(until[6:8]))
                if all_day and day > limit:
                    break
                if not all_day and d.astimezone(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') > until:
                    break
            if rule['FREQ'] == 'DAILY' or (DAYS[day.weekday()] in days if days else day.weekday() == first.weekday()):
                out.append(d)
            d += datetime.timedelta(days=1)
        return out

    def instances(self, mid):
        master = self.items[mid]
        out = []
        for d in self.expand(master):
            key = d.strftime('%Y%m%d')
            if 'date' in master['start']:
                length = datetime.date.fromisoformat(master['end']['date']) - datetime.date.fromisoformat(master['start']['date'])
                when, end = {'date': d.isoformat()}, {'date': (d + length).isoformat()}
            else:
                length = datetime.datetime.fromisoformat(master['end']['dateTime']) - datetime.datetime.fromisoformat(master['start']['dateTime'])
                when = {'dateTime': d.isoformat(), 'timeZone': master['start'].get('timeZone')}
                end = {'dateTime': (d + length).isoformat(), 'timeZone': master['end'].get('timeZone')}
            out.append({'id': f'{mid}_{key}', 'recurringEventId': mid, 'summary': master.get('summary'),
                        'start': when, 'end': end, 'originalStartTime': dict(when)})
        return out

    def titles(self):
        """Every repeat now on the calendar: (day, title, time)."""
        rows = []
        for mid, m in self.items.items():
            for i in self.instances(mid):
                when = i['start'].get('date') or i['start']['dateTime']
                rows.append((when[:10], m.get('summary'), when[11:16]))
        return sorted(rows)

    def __call__(self, method, url, params=None, body=None):
        self.calls.append((method, url, copy.deepcopy(params), copy.deepcopy(body)))
        path = url[len(BASE):].strip('/')
        if method == 'GET' and path.endswith('/instances'):
            mid = path.split('/')[0]
            return {'items': self.instances(mid)}
        if method == 'GET':
            if path in self.items:
                return copy.deepcopy(self.items[path])
            mid = path.rsplit('_', 1)[0]
            return next(copy.deepcopy(i) for i in self.instances(mid) if i['id'] == path)
        if method == 'POST':
            self.n += 1
            new = {**copy.deepcopy(body), 'id': f'new{self.n}'}
            self.items[new['id']] = new
            return copy.deepcopy(new)
        if method == 'PATCH':
            if self.fail_patch:
                raise mailcal.GoogleError(500, 'backend', 'Google failed')
            self.items[path].update(copy.deepcopy(body))
            return copy.deepcopy(self.items[path])
        if method == 'DELETE':
            del self.items[path]
            return {}
        raise AssertionError(method)


WEEKLY10 = {'id': 'gym', 'summary': 'Gym', 'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=10'],
            'attendees': [{'email': 'ann@example.com', 'responseStatus': 'accepted'}], 'colorId': '5',
            'start': {'dateTime': '2026-11-02T18:00:00+07:00', 'timeZone': 'Asia/Bangkok'},
            'end': {'dateTime': '2026-11-02T19:00:00+07:00', 'timeZone': 'Asia/Bangkok'}}
OPEN = {'id': 'sync', 'summary': 'Sync', 'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO'],
        'start': {'dateTime': '2026-11-02T10:00:00+07:00', 'timeZone': 'Asia/Bangkok'},
        'end': {'dateTime': '2026-11-02T10:30:00+07:00', 'timeZone': 'Asia/Bangkok'}}
ALLDAY = {'id': 'mkt', 'summary': 'Market', 'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=SA;UNTIL=20261226'],
          'start': {'date': '2026-11-07'}, 'end': {'date': '2026-11-08'}}


class Following(unittest.TestCase):
    def test_fourth_of_ten_changes_only_it_and_later(self):
        cal = FakeCalendar(WEEKLY10)
        out = mailcal.calendar_update_event(cal, {'id': 'gym_20261123', 'scope': 'following', 'title': 'Gym (new place)'})
        self.assertEqual(out['scope'], 'following')
        rows = cal.titles()
        self.assertEqual(len(rows), 10)
        self.assertEqual([r[1] for r in rows[:3]], ['Gym'] * 3)
        self.assertEqual([r[1] for r in rows[3:]], ['Gym (new place)'] * 7)
        self.assertEqual([r[0] for r in rows[:4]], ['2026-11-02', '2026-11-09', '2026-11-16', '2026-11-23'])
        self.assertEqual(cal.items['gym']['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=3'])
        new = cal.items[out['series_id']]
        self.assertEqual(new['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=7'])
        # The new series keeps the series' guests, colour and own time zone, and is marked as the owner's.
        self.assertEqual(new['attendees'], [{'email': 'ann@example.com', 'responseStatus': 'accepted'}])
        self.assertEqual((new['colorId'], new['start']['timeZone']), ('5', 'Asia/Bangkok'))
        self.assertEqual(new['extendedProperties'], {'private': {'wizardBy': 'owner'}})
        # The new series is created before the old one is cut, so a failure never loses repeats.
        self.assertEqual([c[0] for c in cal.calls if c[0] != 'GET'], ['POST', 'PATCH'])

    def test_drag_a_repeat_to_tuesday_moves_the_rest(self):
        cal = FakeCalendar(OPEN)
        mailcal.calendar_update_event(cal, {'id': 'sync_20261116', 'scope': 'following', 'send_updates': 'none',
                                            'start': '2026-11-17T11:00:00+07:00', 'end': '2026-11-17T11:30:00+07:00'})
        self.assertEqual(cal.items['sync']['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20261116T025959Z'])
        rows = cal.titles()
        self.assertEqual(rows[:2], [('2026-11-02', 'Sync', '10:00'), ('2026-11-09', 'Sync', '10:00')])
        self.assertEqual(rows[2:4], [('2026-11-17', 'Sync', '11:00'), ('2026-11-24', 'Sync', '11:00')])
        new = [m for k, m in cal.items.items() if k != 'sync'][0]
        self.assertEqual(new['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=TU'])
        self.assertTrue(all(c[2].get('sendUpdates') == 'none' for c in cal.calls if c[0] in ('POST', 'PATCH')))

    def test_new_rule_from_here_on(self):
        cal = FakeCalendar(OPEN)
        mailcal.calendar_update_event(cal, {'id': 'sync_20261116', 'scope': 'following', 'recurrence': ['RRULE:FREQ=DAILY;COUNT=3']})
        rows = [r[0] for r in cal.titles()]
        self.assertEqual(rows, ['2026-11-02', '2026-11-09', '2026-11-16', '2026-11-17', '2026-11-18'])

    def test_first_repeat_is_the_whole_series(self):
        cal = FakeCalendar(WEEKLY10)
        mailcal.calendar_update_event(cal, {'id': 'gym_20261102', 'scope': 'following', 'title': 'Swim'})
        self.assertEqual(list(cal.items), ['gym'])
        self.assertEqual(cal.items['gym']['summary'], 'Swim')
        self.assertEqual(cal.items['gym']['recurrence'], WEEKLY10['recurrence'])

    def test_all_day_series(self):
        cal = FakeCalendar(ALLDAY)
        mailcal.calendar_update_event(cal, {'id': 'mkt_20261121', 'scope': 'following', 'location': 'Old town'})
        self.assertEqual(cal.items['mkt']['recurrence'], ['RRULE:FREQ=WEEKLY;BYDAY=SA;UNTIL=20261120'])
        rows = cal.titles()
        self.assertEqual([r[0] for r in rows], ['2026-11-07', '2026-11-14', '2026-11-21', '2026-11-28', '2026-12-05',
                                                '2026-12-12', '2026-12-19', '2026-12-26'])
        new = [m for k, m in cal.items.items() if k != 'mkt'][0]
        self.assertEqual((new['start'], new['end'], new['location']), ({'date': '2026-11-21'}, {'date': '2026-11-22'}, 'Old town'))

    def test_failed_cut_takes_the_new_series_away(self):
        cal = FakeCalendar(OPEN)
        cal.fail_patch = True
        with self.assertRaises(mailcal.GoogleError):
            mailcal.calendar_update_event(cal, {'id': 'sync_20261116', 'scope': 'following', 'title': 'X'})
        self.assertEqual(list(cal.items), ['sync'])

    def test_refusals(self):
        single = {'id': 'one', 'summary': 'Dentist', 'start': {'dateTime': '2026-11-04T10:00:00+07:00'},
                  'end': {'dateTime': '2026-11-04T11:00:00+07:00'}}
        cal = FakeCalendar(OPEN, single)
        for args in ({'id': 'one', 'scope': 'following', 'title': 'x'},
                     {'id': 'sync_20261116', 'scope': 'following'},
                     {'id': 'sync_20261116', 'scope': 'following', 'recurrence': []},
                     {'id': 'sync_20261116', 'scope': 'following', 'shift_start_minutes': 30},
                     {'id': 'sync_20261116', 'scope': 'later', 'title': 'x'}):
            with self.assertRaises(mailcal.BadArgs, msg=args):
                mailcal.calendar_update_event(cal, args)
        self.assertEqual([c[0] for c in cal.calls if c[0] != 'GET'], [])


class SeriesDetails(unittest.TestCase):
    def test_every_repeat_gets_the_details(self):
        cal = FakeCalendar(OPEN)
        mailcal.calendar_update_event(cal, {'id': 'sync_20261116', 'scope': 'series', 'color': '3', 'busy': False,
                                            'reminders': [30, 1440], 'add_meet': True})
        method, url, params, body = cal.calls[-1]
        self.assertEqual((method, url), ('PATCH', f'{BASE}/sync'))
        self.assertEqual(params, {'sendUpdates': 'all', 'conferenceDataVersion': 1})
        self.assertEqual((body['colorId'], body['transparency']), ('3', 'transparent'))
        self.assertEqual(body['reminders']['overrides'], [{'method': 'popup', 'minutes': 30}, {'method': 'popup', 'minutes': 1440}])
        self.assertNotIn('start', body)
        self.assertNotIn('recurrence', body)
        with self.assertRaises(mailcal.BadArgs):
            mailcal.calendar_update_event(cal, {'id': 'sync_20261116', 'scope': 'series'})


class DeleteFollowing(unittest.TestCase):
    def test_delete_fourth_and_later(self):
        cal = FakeCalendar(WEEKLY10)
        out = mailcal.calendar_delete_event(cal, {'id': 'gym_20261123', 'scope': 'following', 'send_updates': 'none'})
        self.assertEqual(out['scope'], 'following')
        self.assertEqual([r[0] for r in cal.titles()], ['2026-11-02', '2026-11-09', '2026-11-16'])
        self.assertEqual(cal.calls[-1][2], {'sendUpdates': 'none'})

    def test_delete_from_the_first_or_every_repeat(self):
        for event, scope in (('sync_20261102', 'following'), ('sync_20261116', 'series')):
            cal = FakeCalendar(OPEN)
            mailcal.calendar_delete_event(cal, {'id': event, 'scope': scope})
            self.assertEqual(cal.items, {})
            self.assertEqual(cal.calls[-1][:2], ('DELETE', f'{BASE}/sync'))

    def test_one_repeat_and_refusals(self):
        cal = FakeCalendar(OPEN)
        cal.items['one'] = {'id': 'one', 'start': {'date': '2026-11-04'}, 'end': {'date': '2026-11-05'}}
        mailcal.calendar_delete_event(cal, {'id': 'one'})
        self.assertNotIn('one', cal.items)
        with self.assertRaises(mailcal.BadArgs):
            mailcal.calendar_delete_event(cal, {'id': 'sync_20261116', 'scope': 'later'})
        cal.items['solo'] = {'id': 'solo', 'start': {'date': '2026-11-04'}, 'end': {'date': '2026-11-05'}}
        with self.assertRaises(mailcal.BadArgs):
            mailcal.calendar_delete_event(cal, {'id': 'solo', 'scope': 'following'})

    def test_listed_as_a_feature(self):
        self.assertIn('following', mailcal.FEATURES)
        tools = {t['name']: t for t in mailcal.mcp_tools()}
        for name in ('calendar_update_event', 'calendar_delete_event'):
            self.assertIn('following', tools[name]['inputSchema']['properties']['scope']['enum'])


if __name__ == '__main__':
    unittest.main()
