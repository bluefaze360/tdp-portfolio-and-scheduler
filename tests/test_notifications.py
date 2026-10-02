import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError

import notifications
from extensions import db
from models import Appointment, Notification

from helpers import DatabaseTestCase


class FakeSender:
    name = 'fake'

    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def send(self, notification):
        if self.fail:
            raise RuntimeError('provider rejected message')
        self.sent.append(notification.id)
        return f'msg-{notification.id}'


class NotificationServiceTestCase(DatabaseTestCase):
    def queue(self, recipient='a@example.com', channel='email'):
        notification = notifications.queue_notification(channel, recipient, {'template': 'test'})
        db.session.commit()
        return notification

    def test_queue_notification_creates_pending_row(self):
        notification = self.queue()
        stored = db.session.get(Notification, notification.id)
        self.assertEqual(stored.status, 'pending')
        self.assertEqual(stored.attempts, 0)
        self.assertEqual(stored.payload, {'template': 'test'})
        self.assertIsNotNone(stored.created_at)

    def test_dispatch_success(self):
        notification = self.queue()
        self.assertTrue(notifications.dispatch(notification, FakeSender()))
        self.assertEqual(notification.status, 'sent')
        self.assertEqual(notification.provider, 'fake')
        self.assertEqual(notification.provider_message_id, f'msg-{notification.id}')
        self.assertEqual(notification.attempts, 1)
        self.assertIsNotNone(notification.sent_at)

    def test_dispatch_failure_is_recorded(self):
        notification = self.queue()
        self.assertFalse(notifications.dispatch(notification, FakeSender(fail=True)))
        self.assertEqual(notification.status, 'failed')
        self.assertEqual(notification.error, 'provider rejected message')
        self.assertEqual(notification.attempts, 1)
        self.assertIsNone(notification.sent_at)

    def test_dispatch_pending_is_noop_without_provider(self):
        self.queue()
        self.assertEqual(notifications.dispatch_pending(), 0)
        self.assertEqual(Notification.query.one().status, 'pending')

    def test_dispatch_pending_sends_oldest_first_up_to_limit(self):
        first, second, third = (self.queue(f'{n}@example.com') for n in range(3))
        sender = FakeSender()
        with patch('notifications.get_sender', return_value=sender):
            self.assertEqual(notifications.dispatch_pending(limit=2), 2)
        self.assertEqual(sender.sent, [first.id, second.id])
        self.assertEqual(db.session.get(Notification, third.id).status, 'pending')

    def test_cli_command(self):
        self.queue()
        result = self.app.test_cli_runner().invoke(args=['dispatch-notifications'])
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Sent 0 notification(s).', result.output)


class ConstraintTestCase(DatabaseTestCase):
    def assert_rejected(self, obj):
        db.session.add(obj)
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def appointment(self, **overrides):
        fields = dict(
            client_name='Jordan',
            client_email='jordan@example.com',
            project_type='Interior Painting',
            requested_start=datetime(2099, 1, 1, tzinfo=timezone.utc),
        )
        fields.update(overrides)
        return Appointment(**fields)

    def test_appointment_status_must_be_known(self):
        self.assert_rejected(self.appointment(status='done'))

    def test_latitude_and_longitude_must_be_set_together(self):
        self.assert_rejected(self.appointment(latitude=47.6))

    def test_coordinates_must_be_in_range(self):
        self.assert_rejected(self.appointment(latitude=91, longitude=0))
        self.assert_rejected(self.appointment(latitude=0, longitude=-181))

    def test_notification_status_and_channel_must_be_known(self):
        self.assert_rejected(Notification(channel='fax', recipient='x', payload={}))
        self.assert_rejected(Notification(channel='sms', recipient='x', payload={}, status='queued'))


if __name__ == '__main__':
    unittest.main()
