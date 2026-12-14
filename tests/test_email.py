import os
import unittest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import notifications
from email_sender import SmtpEmailSender, format_local_time, render_email
from extensions import db
from models import Notification

from app import create_app
from helpers import ADMIN_HEADERS, DatabaseTestCase

PACIFIC = ZoneInfo('America/Los_Angeles')
SMTP_CONFIG = {
    'SMTP_HOST': 'smtp.example.com',
    'SMTP_PORT': 587,
    'SMTP_USERNAME': 'bookings@example.com',
    'SMTP_PASSWORD': 'app-password',
}


def payload(**overrides):
    data = {
        'template': 'appointment_requested',
        'appointment_id': 1,
        'client_name': 'Jaden',
        'project_type': 'Exterior Painting',
        'requested_start': '2099-05-01T16:00:00+00:00',
        'address': '123 Main St, Seattle, WA',
    }
    data.update(overrides)
    return data


class RenderEmailTestCase(unittest.TestCase):
    def test_local_time_formatting(self):
        self.assertEqual(
            format_local_time('2099-05-01T16:00:00+00:00', PACIFIC),
            'Friday, May 1, 2099 at 9:00 AM PDT',
        )
        # Winter: standard time, and midnight-hour edge case.
        self.assertEqual(
            format_local_time('2099-01-15T08:30:00+00:00', PACIFIC),
            'Thursday, January 15, 2099 at 12:30 AM PST',
        )

    def test_every_template_renders(self):
        for template in ('appointment_requested', 'appointment_confirmed', 'appointment_cancelled'):
            with self.subTest(template=template):
                subject, body = render_email(payload(template=template), 'The Duck Painting', PACIFIC)
                self.assertTrue(subject.endswith('- The Duck Painting'))
                self.assertIn('Hi Jaden,', body)
                self.assertIn('Exterior Painting', body)
                self.assertIn('Friday, May 1, 2099 at 9:00 AM PDT', body)

    def test_address_is_optional(self):
        _, with_address = render_email(payload(template='appointment_confirmed'), 'TDP', PACIFIC)
        _, without = render_email(payload(template='appointment_confirmed', address=None), 'TDP', PACIFIC)
        self.assertIn(' at 123 Main St, Seattle, WA.', with_address)
        self.assertNotIn(' at None', without)
        self.assertIn('9:00 AM PDT.', without)

    def test_unknown_template_is_rejected(self):
        with self.assertRaises(ValueError):
            render_email(payload(template='test'), 'TDP', PACIFIC)


class LeadEmailTestCase(unittest.TestCase):
    def lead_payload(self, **overrides):
        data = {
            'template': 'lead_received',
            'lead_id': 1,
            'client_name': 'Alex',
            'client_email': 'alex@example.com',
            'client_phone': None,
            'project_type': 'Interior Painting',
            'message': 'Two bedrooms\nand a hallway',
            'reply_to': 'alex@example.com',
        }
        data.update(overrides)
        return data

    def test_lead_template_renders(self):
        subject, body = render_email(self.lead_payload(), 'TDP', PACIFIC)
        self.assertEqual(subject, 'New contact form lead - TDP')
        self.assertIn('Alex sent a message', body)
        self.assertIn('Email: alex@example.com', body)
        self.assertIn('Phone: not given', body)
        self.assertIn('Two bedrooms\nand a hallway', body)

    def test_reply_to_is_the_lead(self):
        sender = SmtpEmailSender.from_config(SMTP_CONFIG)
        message = sender.build_message(
            Notification(channel='email', recipient='owner@example.com', payload=self.lead_payload()))
        self.assertEqual(message['To'], 'owner@example.com')
        self.assertEqual(message['Reply-To'], 'alex@example.com')

    def test_reply_to_with_line_break_is_dropped(self):
        sender = SmtpEmailSender.from_config(SMTP_CONFIG)
        payload = self.lead_payload(reply_to='alex@example.com\r\nBcc: x@example.com')
        message = sender.build_message(
            Notification(channel='email', recipient='owner@example.com', payload=payload))
        self.assertIsNone(message['Reply-To'])
        self.assertIsNone(message['Bcc'])


class SmtpEmailSenderTestCase(unittest.TestCase):
    def sender(self, **overrides):
        config = dict(SMTP_CONFIG, **overrides)
        return SmtpEmailSender.from_config(config)

    def notification(self):
        return Notification(channel='email', recipient='jaden@example.com', payload=payload())

    def test_from_config_requires_host(self):
        self.assertIsNone(SmtpEmailSender.from_config({}))
        sender = self.sender()
        self.assertEqual(sender.from_address, 'bookings@example.com')  # defaults to username
        self.assertEqual(self.sender(EMAIL_FROM='hello@example.com').from_address, 'hello@example.com')

    @patch('email_sender.smtplib.SMTP')
    def test_send_uses_starttls_on_587(self, mock_smtp):
        server = mock_smtp.return_value.__enter__.return_value
        message_id = self.sender().send(self.notification())

        mock_smtp.assert_called_once_with('smtp.example.com', 587, timeout=15)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with('bookings@example.com', 'app-password')
        message = server.send_message.call_args.args[0]
        self.assertEqual(message['To'], 'jaden@example.com')
        self.assertEqual(message['From'], 'The Duck Painting <bookings@example.com>')
        self.assertIn('We received your consultation request', message['Subject'])
        self.assertEqual(message_id, message['Message-ID'])

    @patch('email_sender.smtplib.SMTP_SSL')
    def test_send_uses_implicit_tls_on_465(self, mock_smtp_ssl):
        server = mock_smtp_ssl.return_value.__enter__.return_value
        self.sender(SMTP_PORT=465).send(self.notification())
        mock_smtp_ssl.assert_called_once_with('smtp.example.com', 465, timeout=15)
        server.starttls.assert_not_called()
        server.send_message.assert_called_once()


class EmailDispatchTestCase(DatabaseTestCase):
    app_overrides = SMTP_CONFIG

    def test_get_sender(self):
        self.assertIsInstance(notifications.get_sender('email'), SmtpEmailSender)
        self.assertIsNone(notifications.get_sender('sms'))
        self.app.config['SMTP_HOST'] = None
        self.assertIsNone(notifications.get_sender('email'))

    @patch('email_sender.smtplib.SMTP')
    def test_booking_email_is_sent_and_sms_stays_pending(self, mock_smtp):
        server = mock_smtp.return_value.__enter__.return_value
        response = self.client.post('/api/appointments', json={
            'client_name': 'Jaden',
            'client_email': 'jaden@example.com',
            'client_phone': '555-0101',
            'project_type': 'Exterior Painting',
            'requested_start': '2099-05-01T09:00:00-07:00',
        })
        self.assertEqual(response.status_code, 201)

        self.assertEqual(notifications.dispatch_pending(), 1)
        self.assertEqual(server.send_message.call_count, 1)
        statuses = {n.channel: (n.status, n.provider) for n in Notification.query.all()}
        self.assertEqual(statuses, {'email': ('sent', 'smtp'), 'sms': ('pending', None)})

    @patch('email_sender.smtplib.SMTP')
    def test_cancellation_email(self, mock_smtp):
        server = mock_smtp.return_value.__enter__.return_value
        appointment_id = self.client.post('/api/appointments', json={
            'client_name': 'Jaden',
            'client_email': 'jaden@example.com',
            'project_type': 'Exterior Painting',
            'requested_start': '2099-05-01T09:00:00-07:00',
        }).get_json()['id']
        self.client.patch(f'/api/appointments/{appointment_id}', json={'status': 'cancelled'},
                          headers=ADMIN_HEADERS)

        self.assertEqual(notifications.dispatch_pending(), 2)
        subjects = [call.args[0]['Subject'] for call in server.send_message.call_args_list]
        self.assertIn('Your consultation has been cancelled - The Duck Painting', subjects)

    @patch('email_sender.smtplib.SMTP')
    def test_smtp_error_is_recorded_as_failed(self, mock_smtp):
        mock_smtp.return_value.__enter__.return_value.login.side_effect = OSError('auth failed')
        notifications.queue_notification('email', 'jaden@example.com', payload())
        db.session.commit()

        self.assertEqual(notifications.dispatch_pending(), 0)
        notification = Notification.query.one()
        self.assertEqual(notification.status, 'failed')
        self.assertEqual(notification.error, 'auth failed')

    def test_pending_sms_does_not_block_email(self):
        for n in range(3):
            notifications.queue_notification('sms', f'555-010{n}', payload())
        notifications.queue_notification('email', 'jaden@example.com', payload())
        db.session.commit()
        sender = MagicMock(name='sender')
        sender.name = 'fake'
        sender.send.return_value = 'msg-1'
        with patch('notifications.get_sender', side_effect=lambda c: sender if c == 'email' else None):
            self.assertEqual(notifications.dispatch_pending(limit=1), 1)
        self.assertEqual(Notification.query.filter_by(channel='email').one().status, 'sent')


class LeadAlertTestCase(DatabaseTestCase):
    app_overrides = dict(SMTP_CONFIG, OWNER_EMAIL='owner@example.com')

    def contact(self):
        return self.client.post('/api/contact', json={
            'name': 'Alex',
            'email': 'alex@example.com',
            'phone': '555-0100',
            'project_type': 'Interior Painting',
            'message': 'Need two bedrooms painted',
        })

    @patch('email_sender.smtplib.SMTP')
    def test_new_lead_emails_the_owner(self, mock_smtp):
        server = mock_smtp.return_value.__enter__.return_value
        self.assertEqual(self.contact().status_code, 201)

        notification = Notification.query.one()
        self.assertEqual(notification.recipient, 'owner@example.com')
        self.assertIsNotNone(notification.lead_id)
        self.assertIsNone(notification.appointment_id)

        self.assertEqual(notifications.dispatch_pending(), 1)
        message = server.send_message.call_args.args[0]
        self.assertEqual(message['To'], 'owner@example.com')
        self.assertEqual(message['Reply-To'], 'alex@example.com')
        self.assertIn('New contact form lead', message['Subject'])
        self.assertIn('Need two bedrooms painted', message.get_content())

    def test_no_alert_without_owner_email(self):
        self.app.config['OWNER_EMAIL'] = None
        self.assertEqual(self.contact().status_code, 201)
        self.assertEqual(Notification.query.count(), 0)


class DispatchWorkerTestCase(DatabaseTestCase):
    @patch('notifications.start_dispatch_worker')
    def test_worker_starts_once_when_enabled(self, mock_start):
        self.app.config['NOTIFICATION_DISPATCH_INTERVAL'] = 60
        self.client.get('/api/services')
        self.client.get('/api/services')
        mock_start.assert_called_once_with(self.app, 60)

    def test_worker_on_by_default(self):
        env = {k: v for k, v in os.environ.items() if k != 'NOTIFICATION_DISPATCH_INTERVAL'}
        with patch.dict(os.environ, env, clear=True):
            app = create_app({'SQLALCHEMY_DATABASE_URI': 'sqlite://'})
        self.assertEqual(app.config['NOTIFICATION_DISPATCH_INTERVAL'], 30)

    @patch('notifications.start_dispatch_worker')
    def test_worker_off_when_interval_is_zero(self, mock_start):
        self.app.config['NOTIFICATION_DISPATCH_INTERVAL'] = 0
        self.client.get('/api/services')
        mock_start.assert_not_called()

    @patch('notifications.dispatch_pending', side_effect=RuntimeError('db down'))
    def test_background_pass_swallows_errors(self, _):
        with self.assertLogs('notifications', 'ERROR'):
            notifications.run_dispatch_once(self.app)


if __name__ == '__main__':
    unittest.main()
