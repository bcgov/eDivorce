import io
import logging
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from django.conf import Settings, settings
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.test import Client, TestCase, override_settings
from django.urls import path
from mozilla_django_oidc.views import OIDCAuthenticationCallbackView

from edivorce.apps.core.middleware.keycloak import EDivorceKeycloakBackend
from edivorce.apps.core.models import BceidUser


def protected_view(request):
    get_token(request)
    return HttpResponse(status=200 if request.user.is_authenticated else 401)


urlpatterns = [
    path('oidc/callback/', OIDCAuthenticationCallbackView.as_view(),
         name='oidc_authentication_callback'),
    path('protected/', protected_view),
]


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=[
        'django.contrib.sessions.middleware.SessionMiddleware',
        'django.middleware.csrf.CsrfViewMiddleware',
        'django.contrib.auth.middleware.AuthenticationMiddleware',
    ],
    LOGIN_REDIRECT_URL='/protected/',
)
class AuthenticationSecurityTests(TestCase):

    def _check_login_and_csrf(self, settings_module, secure):
        environment_type = 'prod' if secure else 'localdev'
        with mock.patch.dict('os.environ', {'ENVIRONMENT_TYPE': environment_type}), \
                mock.patch('mozilla_django_oidc.utils.absolutify'):
            cookie_settings = Settings(settings_module)

        claims = {
            'sub': 'synthetic-subject-id',
            'universal-id': 'ef100000-0000-4000-8000-000000000001',
            'email': 'synthetic-login@example.invalid',
            'given_name': 'SyntheticGivenName',
            'family_name': 'SyntheticFamilyName',
            'preferred_username': 'synthetic-account-id',
        }
        output = io.StringIO()
        root_logger = logging.getLogger()
        self.addCleanup(root_logger.setLevel, root_logger.level)
        root_logger.setLevel(logging.DEBUG)
        client = Client(enforce_csrf_checks=True)

        with self.settings(
            SESSION_COOKIE_SECURE=cookie_settings.SESSION_COOKIE_SECURE,
            CSRF_COOKIE_SECURE=cookie_settings.CSRF_COOKIE_SECURE,
        ), mock.patch.object(root_logger, 'handlers', [logging.StreamHandler(output)]), \
                redirect_stdout(output), redirect_stderr(output), \
                mock.patch.object(EDivorceKeycloakBackend, 'get_token',
                                  return_value={'id_token': 'synthetic-id-token',
                                                'access_token': 'synthetic-access-token'}), \
                mock.patch.object(EDivorceKeycloakBackend, 'verify_token',
                                  return_value={'sub': claims['sub']}), \
                mock.patch.object(EDivorceKeycloakBackend, 'get_userinfo', return_value=claims):
            for attempt in range(2):
                with self.subTest(attempt=attempt):
                    session = client.session
                    session['oidc_states'] = {'synthetic-state': {'nonce': 'synthetic-nonce'}}
                    session.save()
                    response = client.get(
                        '/oidc/callback/',
                        {'state': 'synthetic-state', 'code': 'synthetic-code'},
                        secure=secure,
                    )

                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response.url, '/protected/')
                    session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
                    self.assertEqual(bool(session_cookie['secure']), secure)
                    protected_response = client.get('/protected/', secure=secure)
                    self.assertEqual(protected_response.status_code, 200)
                    csrf_cookie = protected_response.cookies[settings.CSRF_COOKIE_NAME]
                    self.assertEqual(bool(csrf_cookie['secure']), secure)
                    self.assertEqual(client.post('/protected/', secure=secure).status_code, 403)
                    csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
                    self.assertEqual(client.post(
                        '/protected/', secure=secure, HTTP_X_CSRFTOKEN=csrf_token,
                        HTTP_ORIGIN='https://testserver' if secure else 'http://testserver',
                    ).status_code, 200)

        self.assertEqual(BceidUser.objects.filter(user_guid=claims['universal-id']).count(), 1)
        self.assertFalse(any(value in output.getvalue() for value in claims.values()),
                         'Login output contains personal data')

    def test_https_login_and_csrf_use_secure_cookies_without_logging_claims(self):
        self._check_login_and_csrf('edivorce.settings.openshift', secure=True)

    def test_local_http_login_and_csrf_remain_usable(self):
        self._check_login_and_csrf('edivorce.settings.local', secure=False)
