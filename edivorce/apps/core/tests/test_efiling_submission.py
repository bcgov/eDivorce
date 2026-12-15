import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from django.contrib.sessions.middleware import SessionMiddleware
from django.test import TransactionTestCase
from django.test.client import RequestFactory

from edivorce.apps.core.utils.efiling_submission import EFilingSubmission
from edivorce.apps.core.utils.efiling_packaging import EFilingPackaging
from edivorce.apps.core.utils.efiling_court_locations import EFilingCourtLocations

SAMPLE_TOKEN_RESPONSE = {
    "access_token": "klkadlfjadsfkj",
    "expires_in": 300,
    "refresh_expires_in": 1800,
    "refresh_token": "ljasdfjaofijwekfjadslkjf",
    "token_type": "bearer",
    "not-before-policy": 0,
    "session_state": "bed88a31-4d73-4f31-a4ee-dd8aa225d801",
    "scope": "email profile"
}

INITIAL_DOC_UPLOAD_RESPONSE = {
    "submissionId": "70fc9ce1-0cd6-4170-b842-bbabb88452a9",
    "received": 1
}

GENERATE_URL_RESPONSE = {
    "expiryDate": 1597775531035,
    "efilingUrl": "http://efiling.gov.bc.ca/efiling?submissionId=adfadsf&transactionId=adsfadsf"
}

GENERATE_URL_RESPONSE_ERROR = {
    "error": "403",
    "message": "Request does not meet criteria"
}


class EFilingSubmissionTests(TransactionTestCase):

    def setUp(self):
        get_response = mock.MagicMock()
        # Every test needs access to the request factory.
        self.factory = RequestFactory()

        self.request = self.factory.get('/')
        middleware = SessionMiddleware(get_response)
        middleware.process_request(self.request)
        self.request.session.save()

        self.packaging = EFilingPackaging(initial_filing=True)
        self.hub = EFilingSubmission(initial_filing=True, packaging=self.packaging)

    def _mock_response(self, status=200, text="Text", json_data=None, raise_for_status=None):
        mock_resp = mock.Mock()
        mock_resp.raise_for_status = mock.Mock()
        if raise_for_status:
            mock_resp.raise_for_status.side_effect = raise_for_status
        mock_resp.status_code = status
        mock_resp.text = text
        if json_data:
            mock_resp.json = mock.Mock(
                return_value=json_data
            )
        return mock_resp

    @mock.patch('requests.post')
    def test_get_token(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(SAMPLE_TOKEN_RESPONSE))

        # pylint: disable=protected-access
        self.assertTrue(self.hub._get_token())
        self.assertEqual(self.hub.access_token, SAMPLE_TOKEN_RESPONSE['access_token'])

    @mock.patch('requests.post')
    def test_get_token_error(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(SAMPLE_TOKEN_RESPONSE), status=401)

        # pylint: disable=protected-access
        self.assertFalse(self.hub._get_token())
        self.assertFalse("access_token" in self.request.session)

    @mock.patch('requests.post')
    def test_renew_token(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(SAMPLE_TOKEN_RESPONSE))
        self.hub.refresh_token = 'alskdfjadlfads'

        # pylint: disable=protected-access
        self.assertTrue(self.hub._refresh_token())
        self.assertEqual(self.hub.access_token, SAMPLE_TOKEN_RESPONSE['access_token'])

    @mock.patch('requests.post')
    def test_renew_token_anon(self, mock_request_post):
        # if we don't have a refresh token in session, this should fail
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(SAMPLE_TOKEN_RESPONSE))

        # pylint: disable=protected-access
        self.assertFalse(self.hub._refresh_token())
        self.assertFalse("access_token" in self.request.session)

    @mock.patch('requests.post')
    def test_renew_token_error(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(SAMPLE_TOKEN_RESPONSE), status=401)
        self.hub.refresh_token = 'alskdfjadlfads'

        # pylint: disable=protected-access
        self.assertTrue(self.hub._refresh_token())
        self.assertEqual(self.hub.access_token, SAMPLE_TOKEN_RESPONSE['access_token'])

    @mock.patch('requests.post')
    def test_get_api_success(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE))
        self.hub.access_token = 'aslkfjadskfjd'

        # pylint: disable=protected-access
        response = self.hub._get_api('https://somewhere.com', 'alksdjfa')

        self.assertTrue(response)
        self.assertEqual(response.status_code, 200)
        response = json.loads(response.text)
        self.assertTrue("submissionId" in response)

    @mock.patch('requests.post')
    def test_get_api_expired_token(self, mock_request_post):
        self.hub.access_token = 'aslkfjadskfjd'
        self.hub.refresh_token = 'alskdfjadlfads'

        # we want 3 mock side effects for post .. a 401 on the first and success on token renewal
        mock_request_post.side_effect = [
            self._mock_response(text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE), status=401),
            self._mock_response(text=json.dumps(SAMPLE_TOKEN_RESPONSE)),
            self._mock_response(text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE))
        ]

        # pylint: disable=protected-access
        response = self.hub._get_api('https://somewhere.com', 'alksdjfa')

        self.assertTrue(response)
        self.assertEqual(response.status_code, 200)
        response = json.loads(response.text)
        self.assertTrue("submissionId" in response)

    @mock.patch('requests.post')
    def test_get_api_no_token(self, mock_request_post):
        mock_request_post.return_value = self._mock_response(
            text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE))

        with self.assertRaises(Exception):
            # pylint: disable=protected-access
            _ = self.hub._get_api('https://somewhere.com', 'alksdjfa', 'kasdkfd', {})

    def test_transaction_id_current(self):
        self.request.session['transaction_id'] = 'alksdjflaskdjf'
        # pylint: disable=protected-access
        guid = self.hub._get_transaction(self.request)

        self.assertEqual(guid, 'alksdjflaskdjf')

    def test_transaction_id_empty(self):
        self.assertFalse('transaction_id' in self.request.session)
        # pylint: disable=protected-access
        _ = self.hub._get_transaction(self.request)

        self.assertTrue('transaction_id' in self.request.session)

    def test_bceid_get_current(self):
        self.request.session['bcgov_userguid'] = '70fc9ce1-0cd6-4170-b842-bbabb88452a9'
        with self.settings(DEPLOYMENT_TYPE='prod'):
            # pylint: disable=protected-access
            bceid = self.hub._get_bceid(self.request)
            self.assertEqual(bceid, '70fc9ce1-0cd6-4170-b842-bbabb88452a9')

    def test_bceid_anonymous_user(self):
        with self.settings(DEPLOYMENT_TYPE='prod'):
            # pylint: disable=protected-access
            bceid = self.hub._get_bceid(self.request)
            self.assertFalse(bceid)

    @mock.patch('edivorce.apps.core.utils.efiling_packaging.EFilingPackaging._get_location')
    @mock.patch('edivorce.apps.core.utils.efiling_submission.EFilingSubmission._get_api')
    def test_upload_success(self, mock_get_api, mock_get_location):
        self.request.session['bcgov_userguid'] = '70fc9ce1-0cd6-4170-b842-bbabb88452a9'
        with self.settings(DEPLOYMENT_TYPE='prod'):
            mock_get_api.side_effect = [
                self._mock_response(text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE)),
                self._mock_response(text=json.dumps(GENERATE_URL_RESPONSE))
            ]
            mock_get_location.return_value = "0000"

            redirect, msg = self.hub.upload(self.request, {}, {})

            self.assertTrue(redirect)
            self.assertEqual(redirect, GENERATE_URL_RESPONSE['efilingUrl'])
            self.assertEqual(msg, 'success')

    @mock.patch('edivorce.apps.core.utils.efiling_submission.EFilingSubmission._get_api')
    def test_upload_failed_initial_upload(self, mock_get_api):
        self.request.session['bcgov_userguid'] = '70fc9ce1-0cd6-4170-b842-bbabb88452a9'
        with self.settings(DEPLOYMENT_TYPE='prod'):
            mock_get_api.side_effect = [
                self._mock_response(text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE), status=401),
                self._mock_response(text=json.dumps(GENERATE_URL_RESPONSE))
            ]
            redirect, _ = self.hub.upload(self.request, {}, {})

            self.assertFalse(redirect)

    @mock.patch('edivorce.apps.core.utils.efiling_packaging.EFilingPackaging._get_location')
    @mock.patch('edivorce.apps.core.utils.efiling_submission.EFilingSubmission._get_api')
    def test_upload_failed_generate_url(self, mock_get_api, mock_get_location):
        self.request.session['bcgov_userguid'] = '70fc9ce1-0cd6-4170-b842-bbabb88452a9'
        with self.settings(DEPLOYMENT_TYPE='prod'):
            mock_get_api.side_effect = [
                self._mock_response(text=json.dumps(INITIAL_DOC_UPLOAD_RESPONSE)),
                self._mock_response(text=json.dumps(GENERATE_URL_RESPONSE_ERROR), status=403)
            ]
            mock_get_location.return_value = "0000"

            redirect, _ = self.hub.upload(self.request, {}, {})

            self.assertFalse(redirect)

    @mock.patch('edivorce.apps.core.utils.efiling_packaging.EFilingPackaging._get_location',
                return_value='0000')
    @mock.patch('requests.post')
    def test_submission_output_excludes_personal_data(self, mock_post, mock_get_location):
        guid = 'ef100000-0000-4000-8000-000000000002'
        responses = {
            'given_name_1_you': 'SyntheticFirstSpouse',
            'last_name_you': 'SyntheticFirstSurname',
            'given_name_1_spouse': 'SyntheticSecondSpouse',
            'last_name_spouse': 'SyntheticSecondSurname',
            'court_file_number': '9876543210',
        }
        email = 'synthetic-filing@example.invalid'
        submission_id = 'synthetic-submission-id'
        sensitive_values = list(responses.values()) + [guid, email, submission_id]
        sensitive_text = ' '.join(sensitive_values)
        documents = [{'name': 'synthetic.pdf', 'data': {'email': email}}]
        self.request.session['bcgov_userguid'] = guid
        self.hub.initial_filing = False
        self.packaging.initial_filing = False

        for statuses in [(200, 200), (401, 200, 200, 200),
                         (401, 200, 401), (200, 403), (500,)]:
            with self.subTest(statuses=statuses):
                self.hub.access_token = 'synthetic-access-token'
                self.hub.refresh_token = 'synthetic-refresh-token'
                api_responses = []
                for status in statuses:
                    body = {
                        'submissionId': submission_id,
                        'efilingUrl': GENERATE_URL_RESPONSE['efilingUrl'],
                        'access_token': 'synthetic-access-token',
                        'refresh_token': 'synthetic-refresh-token',
                        'error': 'Synthetic error',
                        'message': sensitive_text,
                        'details': [sensitive_text],
                    }
                    response = self._mock_response(status=status, text=json.dumps(body))
                    response.headers = {'WWW-Authenticate': sensitive_text}
                    api_responses.append(response)
                mock_post.reset_mock()
                mock_post.side_effect = api_responses
                stdout, stderr = io.StringIO(), io.StringIO()

                with self.assertLogs(level='DEBUG') as logs, \
                        redirect_stdout(stdout), redirect_stderr(stderr):
                    redirect, message = self.hub.upload(self.request, responses, [], documents)

                if statuses[-1] == 200:
                    self.assertEqual((redirect, message), (GENERATE_URL_RESPONSE['efilingUrl'], 'success'))
                elif statuses[-1] == 401:
                    self.assertEqual((redirect, message), (None, '401 - Authentication Failed'))
                elif statuses[-1] == 403:
                    self.assertEqual((redirect, message), (None, sensitive_text))
                else:
                    self.assertEqual((redirect, message), (None, f'500 - {api_responses[-1].text}'))
                if len(statuses) > 1 and statuses[-1] != 401:
                    package = json.loads(mock_post.call_args.kwargs['data'])
                    self.assertEqual(package['filingPackage']['court']['fileNumber'],
                                     responses['court_file_number'])
                    self.assertEqual(package['filingPackage']['parties'][0]['firstName'],
                                     responses['given_name_1_you'])
                    self.assertEqual(package['filingPackage']['documents'], documents)
                output = stdout.getvalue() + stderr.getvalue() + '\n'.join(logs.output)
                self.assertIn('EFH - Get API', output)
                self.assertFalse(any(value in output for value in sensitive_values),
                                 'Submission output contains personal data')

    @mock.patch('requests.get')
    def test_court_location_output_excludes_response_bodies_and_auth_headers(self, mock_get):
        sensitive_values = ['SyntheticPerson', 'synthetic-court@example.invalid',
                            'synthetic-account', '9876543210']
        sensitive_text = ' '.join(sensitive_values)
        for statuses in [(200,), (401, 200), (401, 401), (500,)]:
            with self.subTest(statuses=statuses):
                hub = EFilingCourtLocations()
                hub.access_token = 'synthetic-access-token'
                api_responses = []
                for status in statuses:
                    response = self._mock_response(
                        status=status, text=json.dumps({'courts': [], 'message': sensitive_text}))
                    response.headers = {'WWW-Authenticate': sensitive_text}
                    api_responses.append(response)
                mock_get.side_effect = api_responses
                stdout, stderr = io.StringIO(), io.StringIO()

                with self.settings(EFILING_HUB_ENABLED=True), \
                        mock.patch('edivorce.apps.core.utils.efiling_court_locations.cache') as cache, \
                        mock.patch.object(hub, '_refresh_token', return_value=True), \
                        self.assertLogs(level='DEBUG') as logs, \
                        redirect_stdout(stdout), redirect_stderr(stderr):
                    cache.get.return_value = None
                    locations = hub.courts(self.request)

                if statuses[-1] == 200:
                    self.assertEqual(locations, {})
                elif statuses[-1] == 401:
                    self.assertIn('Authentication error calling court locations API', locations)
                else:
                    self.assertIn('Error calling court locations API', locations)
                output = stdout.getvalue() + stderr.getvalue() + '\n'.join(logs.output)
                self.assertIn('EFH - Get Locations', output)
                self.assertFalse(any(value in output for value in sensitive_values),
                                 'Court location output contains response data')
