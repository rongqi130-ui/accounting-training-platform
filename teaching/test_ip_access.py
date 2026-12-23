"""Configurable client-IP access control (off by default, opt-in allow/deny)."""
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from platform_config.ip_access import (
    DEFAULT_TRUSTED_PROXIES,
    HEALTH_PATHS,
    client_ip_from_environ,
    ip_access_middleware,
    matches_networks,
    parse_ip_networks,
)
from platform_config.proxy_trust import parse_trusted_proxies


def ok_view(request):
    return HttpResponse("ok", status=200)


class ParseIpNetworksTests(SimpleTestCase):
    def test_empty_means_unconfigured(self):
        for value in (None, "", "   "):
            with self.subTest(value=value):
                self.assertEqual(parse_ip_networks(value), ())

    def test_parses_addresses_and_cidrs(self):
        networks = parse_ip_networks("203.0.113.5, 10.42.0.0/16, ::1")
        self.assertEqual(len(networks), 3)
        self.assertTrue(matches_networks(client_ip_from_environ({"REMOTE_ADDR": "203.0.113.5"}, ()), networks))
        self.assertTrue(matches_networks(client_ip_from_environ({"REMOTE_ADDR": "10.42.7.9"}, ()), networks))
        self.assertTrue(matches_networks(client_ip_from_environ({"REMOTE_ADDR": "::1"}, ()), networks))
        self.assertFalse(matches_networks(client_ip_from_environ({"REMOTE_ADDR": "10.43.0.1"}, ()), networks))

    def test_ipv4_mapped_ipv6_matches_ipv4_network(self):
        networks = parse_ip_networks("10.42.0.0/16")
        self.assertTrue(matches_networks(client_ip_from_environ({"REMOTE_ADDR": "::ffff:10.42.1.2"}, ()), networks))

    def test_rejects_empty_or_invalid_entries(self):
        for value in ("127.0.0.1,", ",,", "not-an-ip", "10.0.0.0/33", "127.0.0.1,bad"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_ip_networks(value)


class ClientIpResolutionTests(SimpleTestCase):
    def test_direct_peer_when_not_trusted(self):
        trusted = parse_trusted_proxies("127.0.0.1")
        env = {"REMOTE_ADDR": "203.0.113.5", "HTTP_X_FORWARDED_FOR": "198.51.100.7"}
        self.assertEqual(str(client_ip_from_environ(env, trusted)), "203.0.113.5")

    def test_trusted_peer_honours_rightmost_untrusted_xff_hop(self):
        trusted = parse_trusted_proxies("127.0.0.1,10.42.0.0/16")
        env = {
            "REMOTE_ADDR": "10.42.1.9",
            "HTTP_X_FORWARDED_FOR": "203.0.113.5, 10.42.1.8",
        }
        self.assertEqual(str(client_ip_from_environ(env, trusted)), "203.0.113.5")

    def test_rightmost_untrusted_hop_is_used(self):
        trusted = parse_trusted_proxies("127.0.0.1")
        env = {
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_X_FORWARDED_FOR": "198.51.100.99, 203.0.113.5",
        }
        # Waitress keeps only the last hop trusted_proxy_count=1 (the one appended
        # by our trusted Nginx); a spoofed prefix cannot override it.
        self.assertEqual(str(client_ip_from_environ(env, trusted)), "203.0.113.5")

    def test_all_trusted_hops_falls_back_to_leftmost(self):
        trusted = parse_trusted_proxies("127.0.0.1,10.42.0.0/16")
        env = {"REMOTE_ADDR": "10.42.1.9", "HTTP_X_FORWARDED_FOR": "10.42.1.8, 127.0.0.1"}
        self.assertEqual(str(client_ip_from_environ(env, trusted)), "10.42.1.8")

    def test_trusted_peer_without_xff_returns_peer(self):
        trusted = parse_trusted_proxies("127.0.0.1")
        self.assertEqual(str(client_ip_from_environ({"REMOTE_ADDR": "127.0.0.1"}, trusted)), "127.0.0.1")

    def test_invalid_peer_returns_none(self):
        trusted = parse_trusted_proxies(DEFAULT_TRUSTED_PROXIES)
        self.assertIsNone(client_ip_from_environ({"REMOTE_ADDR": "garbage"}, trusted))


class IpAccessMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def call(self, path="/login/", **meta):
        request = self.factory.get(path, **meta)
        middleware = ip_access_middleware(ok_view)
        return middleware(request)

    @override_settings(IP_ALLOWED_CLIENTS="", IP_DENIED_CLIENTS="", IP_TRUSTED_PROXIES=DEFAULT_TRUSTED_PROXIES)
    def test_default_is_unrestricted(self):
        self.assertEqual(self.call(REMOTE_ADDR="203.0.113.5").status_code, 200)
        self.assertEqual(self.call(REMOTE_ADDR="198.51.100.7").status_code, 200)

    @override_settings(IP_ALLOWED_CLIENTS="10.42.0.0/16, 203.0.113.5", IP_DENIED_CLIENTS="")
    def test_allow_list_admits_only_listed_clients(self):
        self.assertEqual(self.call(REMOTE_ADDR="203.0.113.5").status_code, 200)
        self.assertEqual(self.call(REMOTE_ADDR="10.42.9.1").status_code, 200)
        denied = self.call(REMOTE_ADDR="198.51.100.7")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.content, b"Forbidden\n")
        self.assertEqual(denied["Cache-Control"], "no-store")

    @override_settings(IP_ALLOWED_CLIENTS="", IP_DENIED_CLIENTS="198.51.100.7, 10.42.0.0/16")
    def test_deny_list_rejects_only_listed_clients(self):
        self.assertEqual(self.call(REMOTE_ADDR="198.51.100.7").status_code, 403)
        self.assertEqual(self.call(REMOTE_ADDR="10.42.5.5").status_code, 403)
        self.assertEqual(self.call(REMOTE_ADDR="203.0.113.5").status_code, 200)

    @override_settings(IP_ALLOWED_CLIENTS="10.42.0.0/16", IP_DENIED_CLIENTS="10.42.5.5")
    def test_deny_takes_precedence_over_allow(self):
        self.assertEqual(self.call(REMOTE_ADDR="10.42.5.5").status_code, 403)
        self.assertEqual(self.call(REMOTE_ADDR="10.42.1.2").status_code, 200)

    @override_settings(IP_ALLOWED_CLIENTS="203.0.113.5", IP_DENIED_CLIENTS="")
    def test_allow_list_evaluates_real_client_behind_trusted_proxy(self):
        meta = {"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "203.0.113.5"}
        self.assertEqual(self.call(**meta).status_code, 200)
        meta = {"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "198.51.100.7"}
        self.assertEqual(self.call(**meta).status_code, 403)

    @override_settings(IP_ALLOWED_CLIENTS="203.0.113.5", IP_DENIED_CLIENTS="")
    def test_health_probes_are_exempt(self):
        for path in sorted(HEALTH_PATHS):
            with self.subTest(path=path):
                self.assertEqual(self.call(path=path, REMOTE_ADDR="198.51.100.7").status_code, 200)

    @override_settings(IP_ALLOWED_CLIENTS="203.0.113.5", IP_DENIED_CLIENTS="")
    def test_unparseable_client_is_denied_when_restricted(self):
        self.assertEqual(self.call(REMOTE_ADDR="not-an-ip").status_code, 403)

    @override_settings(IP_ALLOWED_CLIENTS="", IP_DENIED_CLIENTS="198.51.100.7")
    def test_unparseable_client_is_allowed_when_only_deny_configured(self):
        self.assertEqual(self.call(REMOTE_ADDR="not-an-ip").status_code, 200)
