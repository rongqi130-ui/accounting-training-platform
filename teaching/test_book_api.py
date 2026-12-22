"""3B-2W-W1: tests for the guarded teacher book write API safety layer.

The module registers no URL, so these tests attach it to a test-only URLConf
(`teaching/book_api_test_urls.py`) and go through the real Django request
chain: middleware, CSRF, `request.body` and the response boundary.
"""
import json
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, TooManyFieldsSent, ValidationError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import include, path

from teaching import book_api as api
from teaching.services import TEACHER_GROUP

urlpatterns = [path("api/", include("teaching.book_api_test_urls"))]


def _error(response):
    import json

    return json.loads(response.content)["error"]


class _Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.teacher = users.create_user("w1-teacher", password="pw-w1-teacher")
        cls.teacher.groups.add(Group.objects.create(name=TEACHER_GROUP))
        cls.student = users.create_user("w1-student", password="pw-w1-student")
        cls.disabled = users.create_user("w1-disabled", password="pw-w1-disabled",
                                         is_active=False)
        cls.disabled.groups.add(Group.objects.get(name=TEACHER_GROUP))
        cls.no_group = users.create_user("w1-nogroup", password="pw-w1-nogroup")


# ---------------------------------------------------------------- method


class MethodGuardTests(_Base):
    def test_each_whitelist_rejects_everything_else(self):
        whitelists = {
            "get": api.METHODS_GET,
            "get-post": api.METHODS_GET_POST,
            "get-patch": api.METHODS_GET_PATCH,
            "post": api.METHODS_POST,
        }
        cases = 0
        for slug, allowed in whitelists.items():
            for method in ("GET", "POST", "PATCH", "PUT", "DELETE",
                           "HEAD", "OPTIONS"):
                request = RequestFactory().generic(method, f"/api/{slug}/")
                if method in allowed:
                    self.assertIsNone(api.check_method(request, allowed))
                else:
                    with self.assertRaises(api.BookApiError) as caught:
                        api.check_method(request, allowed)
                    error = caught.exception
                    self.assertEqual(error.code, "method_not_allowed")
                    # `Allow` mirrors the whitelist actually enforced.
                    self.assertEqual(api.error_response(error)["Allow"],
                                     ", ".join(sorted(allowed)))
                    cases += 1
        self.assertEqual(cases, 22)

    def test_allow_matches_whitelist_exactly(self):
        for allowed in (api.METHODS_GET, api.METHODS_GET_POST,
                        api.METHODS_GET_PATCH, api.METHODS_POST):
            request = RequestFactory().delete("/api/x/")
            with self.assertRaises(api.BookApiError) as caught:
                api.check_method(request, allowed)
            header = api.error_response(caught.exception)["Allow"]
            self.assertEqual(set(header.split(", ")), set(allowed))
            self.assertTrue(header)


# ---------------------------------------------------------------- identity


class IdentityTests(_Base):
    def test_anonymous_is_401(self):
        request = RequestFactory().get("/api/x/")
        from django.contrib.auth.models import AnonymousUser

        request.user = AnonymousUser()
        with self.assertRaises(api.BookApiError) as caught:
            api.check_identity(request)
        self.assertEqual(caught.exception.code, "not_authenticated")
        self.assertEqual(api.ERROR_STATUS["not_authenticated"][0], 401)

    def test_disabled_user_is_401_not_403(self):
        # A deactivated account is "no usable identity", not "forbidden".
        self.assertFalse(self.disabled.is_active)
        request = RequestFactory().get("/api/x/")
        request.user = self.disabled
        with self.assertRaises(api.BookApiError) as caught:
            api.check_identity(request)
        self.assertEqual(caught.exception.code, "not_authenticated")

    def test_student_is_403_not_teacher(self):
        request = RequestFactory().get("/api/x/")
        request.user = self.student
        with self.assertRaises(api.BookApiError) as caught:
            api.check_identity(request)
        self.assertEqual(caught.exception.code, "not_teacher")
        self.assertEqual(api.ERROR_STATUS["not_teacher"][0], 403)

    def test_teacher_without_group_is_403(self):
        request = RequestFactory().get("/api/x/")
        request.user = self.no_group
        with self.assertRaises(api.BookApiError) as caught:
            api.check_identity(request)
        self.assertEqual(caught.exception.code, "not_teacher")

    def test_teacher_passes(self):
        request = RequestFactory().get("/api/x/")
        request.user = self.teacher
        self.assertEqual(api.check_identity(request), self.teacher)


# ---------------------------------------------------------------- query


class QueryGuardTests(_Base):
    def _request(self, query):
        request = RequestFactory().get("/api/x/")
        request.META["QUERY_STRING"] = query
        return request

    def test_query_string_ceiling(self):
        # 4095 bytes using few fields, so Django's 1000-field limit stays clear.
        under = self._request("page=1&pad=" + "z" * (4095 - len("page=1&pad=")))
        self.assertEqual(len(under.META["QUERY_STRING"].encode()), 4095)
        api.check_query_guards(under, ("page",))
        # 1025 fields = 4099: over the ceiling, rejected before any expansion.
        over = self._request("page=1&pad=" + "z" * (4099 - len("page=1&pad=")))
        self.assertEqual(len(over.META["QUERY_STRING"].encode()), 4099)
        with self.assertRaises(api.BookApiError) as caught:
            api.check_query_guards(over, ("page",))
        self.assertEqual(caught.exception.code, "invalid_parameters")

    def test_too_many_fields_is_a_guarded_400_not_a_500(self):
        # Django raises TooManyFieldsSent (>1000 fields) when GET is expanded.
        # The byte ceiling must fire first, so the write layer never reaches it.
        from django.core.exceptions import TooManyFieldsSent

        request = self._request("&".join([f"k{i}=1" for i in range(1025)]))
        with self.assertRaises(api.BookApiError) as caught:
            api.check_query_guards(request, ("page",))
        self.assertEqual(api.ERROR_STATUS[caught.exception.code][0], 400)
        # And the framework's own guard is still a 400, never a 500.
        self.assertTrue(issubclass(TooManyFieldsSent, Exception))

    def test_duplicate_known_parameter_rejected(self):
        request = self._request("page=1&page=2")
        with self.assertRaises(api.BookApiError):
            api.check_query_guards(request, ("page",))

    def test_duplicate_after_url_encoding_rejected(self):
        request = self._request("page=1&%70age=2")
        with self.assertRaises(api.BookApiError):
            api.check_query_guards(request, ("page",))

    def test_unknown_parameter_ignored_but_counted(self):
        request = self._request("unknown=1&page=2")
        query = api.check_query_guards(request, ("page",))
        self.assertEqual(query.get("page"), "2")

    def test_value_length_ceiling(self):
        request = self._request("page=" + "1" * 257)
        with self.assertRaises(api.BookApiError):
            api.check_query_guards(request, ("page",))

    def test_pagination_defaults_and_bounds(self):
        cases = [
            ("", ("books",), (1, 20)),
            ("page=2&page_size=50", ("books",), (2, 50)),
            ("", ("vouchers",), (1, 20)),
            ("page_size=200", ("vouchers",), (1, 200)),
        ]
        for query, (kind,), expected in cases:
            request = self._request(query)
            parsed = api.check_query_guards(request, ("page", "page_size"))
            self.assertEqual(api.parse_pagination(parsed, kind), expected)
        for bad in ("page_size=101", "page_size=0", "page=0", "page=abc",
                    "page=-1", "page=1.5", "page=" + "9" * 20):
            request = self._request(bad)
            query = api.check_query_guards(request, ("page", "page_size"))
            with self.assertRaises(api.BookApiError):
                api.parse_pagination(query, "books")

    def test_page_upper_bound_is_int32(self):
        request = self._request("page=2147483647")
        query = api.check_query_guards(request, ("page",))
        self.assertEqual(api.parse_pagination(query, "books")[0], 2147483647)
        request = self._request("page=2147483648")
        query = api.check_query_guards(request, ("page",))
        with self.assertRaises(api.BookApiError):
            api.parse_pagination(query, "books")


# ---------------------------------------------------------------- body


class BodyGuardTests(_Base):
    def _post(self, body=b'{}', content_type="application/json", length="auto"):
        request = RequestFactory().post("/api/echo/", data=body,
                                        content_type=content_type)
        if length == "auto":
            request.META["CONTENT_LENGTH"] = str(len(body))
        elif length is None:
            request.META.pop("CONTENT_LENGTH", None)
        else:
            request.META["CONTENT_LENGTH"] = length
        return request

    def test_content_type_whitelist(self):
        for bad in ("text/plain", "application/x-www-form-urlencoded", "",
                    "application/json; charset=gbk", "text/json"):
            request = self._post(b"{}", content_type=bad)
            with self.assertRaises(api.BookApiError) as caught:
                api.check_content_type(request)
            self.assertEqual(caught.exception.code, "unsupported_media_type")
            self.assertEqual(api.ERROR_STATUS["unsupported_media_type"][0], 415)

    def test_content_type_utf8_variants_accepted(self):
        for good in ("application/json", "application/json; charset=utf-8",
                     "application/json;charset=UTF-8", "Application/JSON"):
            api.check_content_type(self._post(b"{}", content_type=good))

    def test_declared_length_validation(self):
        cases = [(None, "invalid_payload"), ("", "invalid_payload"),
                 ("abc", "invalid_payload"), ("-1", "invalid_payload"),
                 ("1.5", "invalid_payload"), ("9" * 30, "payload_too_large"),
                 ("65537", "payload_too_large"), ("65536", None)]
        for raw, expected in cases:
            request = self._post(b"x" * 8, length=raw)
            if expected is None:
                self.assertEqual(api.declared_body_length(request), 65536)
            else:
                with self.assertRaises(api.BookApiError) as caught:
                    api.declared_body_length(request)
                self.assertEqual(caught.exception.code, expected)

    def test_body_ceiling_65536_and_65537(self):
        # '{"a":"' is 6 bytes and '"}' is 2, so the padding is len - 8.
        exact = b'{"a":"' + b"x" * (65536 - 8) + b'"}'
        self.assertEqual(len(exact), 65536)
        self.assertEqual(api.read_json_body(self._post(exact)),
                         {"a": "x" * (65536 - 8)})
        over = b'{"a":"' + b"x" * (65537 - 8) + b'"}'
        self.assertEqual(len(over), 65537)
        with self.assertRaises(api.BookApiError) as caught:
            api.read_json_body(self._post(over))
        self.assertEqual(caught.exception.code, "payload_too_large")

    def test_length_mismatch_is_rejected(self):
        # Declared shorter than the stream: the truncated body is not trusted.
        request = self._post(b'{"a":12345}', length="3")
        with self.assertRaises(api.BookApiError) as caught:
            api.read_json_body(request)
        self.assertEqual(caught.exception.code, "invalid_payload")

    def test_stream_errors_never_escape_as_500(self):
        # Django raises AssertionError when the stream is shorter than declared;
        # the guard must classify it instead of letting it bubble up.
        request = self._post(b'{"a":1}', length="100")
        with self.assertRaises(api.BookApiError) as caught:
            api.read_json_body(request)
        self.assertEqual(api.ERROR_STATUS[caught.exception.code][0], 400)

    def test_empty_body_is_invalid_json(self):
        # RequestFactory drops CONTENT_TYPE for an empty body, so set it here:
        # the media type is valid and the failure is specifically "no JSON".
        request = RequestFactory().generic("POST", "/api/echo/")
        request.META["CONTENT_TYPE"] = "application/json"
        request.META["CONTENT_LENGTH"] = "0"
        with self.assertRaises(api.BookApiError) as caught:
            api.read_json_body(request)
        self.assertEqual(caught.exception.code, "invalid_json")

    def test_non_utf8_body_rejected(self):
        request = self._post(b'{"a":"\xff\xfe"}')
        with self.assertRaises(api.BookApiError) as caught:
            api.read_json_body(request)
        self.assertEqual(caught.exception.code, "invalid_json")


# ---------------------------------------------------------------- json


class JsonStrictTests(_Base):
    def test_top_level_must_be_object(self):
        for text in ("[]", "null", "1", '"x"', "[1,2]", "true"):
            with self.assertRaises(api.BookApiError) as caught:
                api.parse_json_object(text)
            self.assertEqual(caught.exception.code, "invalid_payload")

    def test_duplicate_keys_top_level_and_nested(self):
        for text in ('{"a":1,"a":2}', '{"o":{"x":1,"x":2}}',
                     '{"l":[{"y":1,"y":2}]}'):
            with self.assertRaises(api.BookApiError) as caught:
                api.parse_json_object(text)
            self.assertEqual(caught.exception.code, "duplicate_json_key")

    def test_nan_and_infinity_rejected(self):
        for text in ('{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}',
                     '{"a":1e999}', '{"a":-1e999}'):
            with self.assertRaises(api.BookApiError) as caught:
                api.parse_json_object(text)
            self.assertEqual(caught.exception.code, "invalid_payload")

    def test_depth_boundary_20_ok_21_rejected(self):
        def nested(depth):
            value = {}
            node = value
            for _ in range(depth - 1):
                node["n"] = {}
                node = node["n"]
            return value

        self.assertIsInstance(api.parse_json_object(_dump(nested(20))), dict)
        with self.assertRaises(api.BookApiError) as caught:
            api.parse_json_object(_dump(nested(21)))
        self.assertEqual(caught.exception.code, "invalid_payload")

    def test_deep_recursion_does_not_raise_500(self):
        text = "{" + '"n":{' * 200 + '"x":1' + "}" * 200 + "}"
        with self.assertRaises(api.BookApiError) as caught:
            api.parse_json_object(text)
        self.assertEqual(api.ERROR_STATUS[caught.exception.code][0], 400)

    def test_surrogate_rejected_in_keys_and_values(self):
        for text in ('{"a":"\\ud800"}', '{"\\udc00":1}',
                     '{"o":["\\udfff"]}'):
            with self.assertRaises(api.BookApiError) as caught:
                api.parse_json_object(text)
            self.assertEqual(caught.exception.code, "invalid_payload")

    def test_malformed_json_is_invalid_json(self):
        for text in ('{"a":', '{"a" 1}', "{", "'x':1"):
            with self.assertRaises(api.BookApiError) as caught:
                api.parse_json_object(text)
            self.assertEqual(caught.exception.code, "invalid_json")


def _dump(value):
    import json

    return json.dumps(value)


# ---------------------------------------------------------------- field tools


class FieldToolTests(_Base):
    def test_bool_slot_rejects_int_and_string(self):
        for bad in (0, 1, "true", None):
            with self.assertRaises(api.BookApiError):
                api.expect_bool({"ready": bad}, "ready")
        self.assertTrue(api.expect_bool({"ready": True}, "ready"))
        self.assertFalse(api.expect_bool({}, "ready"))

    def test_int_slot_rejects_bool(self):
        with self.assertRaises(api.BookApiError):
            api.expect_int({"revision": True}, "revision")
        self.assertEqual(api.expect_int({"revision": 3}, "revision"), 3)

    def test_uuid_never_stringifies_objects(self):
        with self.assertRaises(api.BookApiError):
            api.expect_uuid({"request_key": 12345}, "request_key")
        value = str(uuid4())
        self.assertEqual(str(api.expect_uuid({"request_key": value},
                                             "request_key")), value)
        with self.assertRaises(api.BookApiError):
            api.expect_uuid({"request_key": "x" * 36}, "request_key")

    def test_decimal_string_contract(self):
        self.assertEqual(api.expect_decimal_string("200.00", field="debit"),
                         Decimal("200.00"))
        for bad in (200, 200.0, True, "200.005", "-1", "", "1e5", "0x10", None):
            with self.assertRaises(api.BookApiError):
                api.expect_decimal_string(bad, field="debit")

    def test_unknown_keys_rejected_without_echo(self):
        with self.assertRaises(api.BookApiError) as caught:
            api.require_object_keys({"evil": 1}, {"a"}, ())
        error = caught.exception
        self.assertEqual(error.code, "field_invalid")
        import json

        rendered = json.dumps(error.as_body(), ensure_ascii=False)
        self.assertNotIn("evil", rendered)

    def test_missing_required_fields_listed(self):
        with self.assertRaises(api.BookApiError) as caught:
            api.require_object_keys({}, {"number", "date"}, ("number", "date"))
        body = caught.exception.as_body()
        self.assertEqual(body["error"]["fields"], {
            name: {"code": "required", "message": api.FIELD_MESSAGES["required"]}
            for name in ("number", "date")
        })


# ---------------------------------------------------------------- errors


class ErrorMappingTests(_Base):
    def test_every_code_has_exactly_one_status(self):
        statuses = {}
        for code, (status, _) in api.ERROR_STATUS.items():
            statuses.setdefault(code, status)
        self.assertEqual(len(statuses), 25)
        self.assertEqual(statuses['task_locked'], 409)
        self.assertNotIn("book_not_ready", statuses)
        # A forged status never changes the published one.
        for code, (status, _) in api.ERROR_STATUS.items():
            error = api.BookApiError(999, code)
            response = api.error_response(error)
            self.assertEqual(response.status_code, status, code)
        self.assertEqual(api.ERROR_STATUS["snapshot_capacity_exceeded"][0], 422)

    def test_unknown_code_degrades_to_500(self):
        for forged in (200, 204, 302, 403, 404, 422, 500):
            error = api.BookApiError(forged, "no_such_code")
            response = api.error_response(error)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(_error(response)["code"], "internal_error")

    def test_validation_error_codes_map_to_fixed_statuses(self):
        cases = [
            (ValidationError("x", code="book_busy"), 503, "book_busy"),
            (ValidationError({"book": ValidationError("x", code="voucher_busy")}),
             503, "voucher_busy"),
            (ValidationError("x", code="book_request_conflict"), 409,
             "book_request_conflict"),
            (ValidationError("x", code="book_source_changed"), 409,
             "book_source_changed"),
            (ValidationError("x", code="some_other_thing"), 400, "field_invalid"),
        ]
        for exc, status, code in cases:
            mapped = api.from_validation_error(exc)
            self.assertEqual(api.ERROR_STATUS[mapped.code][0], status)
            self.assertEqual(mapped.code, code)

    def test_conflict_exceptions_map_without_untrusted_revision(self):
        from teaching.dynamic_vouchers import VoucherConflict, VoucherLocked

        current = {"revision": 4, "status": "draft"}
        for exc, code in ((VoucherConflict(current=current), "voucher_conflict"),
                          (VoucherLocked(current=current), "voucher_locked")):
            mapped = api.from_validation_error(exc)
            self.assertEqual(mapped.code, code)
            self.assertIsNone(mapped.params)
            self.assertEqual(mapped.field, "status" if code == "voucher_locked" else "revision")

    def test_permission_denied_takes_resource_from_route(self):
        for resource, code in (("book", "book_not_found"),
                               ("voucher", "voucher_not_found"),
                               ("attachment", "attachment_not_found"),
                               ("resource", "resource_not_found"),
                               ("unknown", "book_not_found")):
            mapped = api.from_permission_denied(PermissionDenied("internal text"),
                                                resource=resource)
            self.assertEqual(mapped.code, code)
            import json

            self.assertNotIn("internal text",
                             json.dumps(mapped.as_body(), ensure_ascii=False))

    def test_params_whitelist_and_types(self):
        error = api.BookApiError(409, "voucher_conflict",
                                 params={"expected": 3, "current": 4,
                                         "secret": "x", "extra": [1]})
        body = error.as_body()
        self.assertEqual(body["error"]["params"], {"expected": 3, "current": 4})
        # bool must not pass an int slot
        error = api.BookApiError(409, "voucher_conflict",
                                 params={"expected": True, "current": 4})
        self.assertEqual(error.as_body()["error"]["params"], {"current": 4})
        # a code with no schema publishes no params
        error = api.BookApiError(400, "invalid_json", params={"a": 1})
        self.assertIsNone(error.as_body()["error"]["params"])

    def test_field_whitelist(self):
        for field in ("revision", "book", "voucher", "payload"):
            self.assertEqual(api.BookApiError(400, "field_invalid",
                                              field=field).as_body()
                             ["error"]["field"], field)
        for bad in ("/etc/passwd", "secret", 123, None, "<script>"):
            self.assertIsNone(api.BookApiError(400, "field_invalid", field=bad)
                              .as_body()["error"]["field"])

    def test_fields_not_published_on_500_class(self):
        error = api.BookApiError(500, "internal_error",
                                 fields={"a": {"code": "too_long",
                                               "message": "x"}})
        self.assertNotIn("fields", error.as_body()["error"])

    def test_field_names_with_control_characters_dropped(self):
        error = api.BookApiError(400, "field_invalid",
                                 fields={"bad\nname": {"message": "x"},
                                         "memo": {"message": "y"}})
        fields = error.as_body()["error"]["fields"]
        self.assertEqual(fields, {"memo": {"code": "invalid",
                                           "message": api.FIELD_MESSAGES["invalid"]}})

    def test_error_ceiling_and_cache_headers(self):
        big = {"a": {"code": "too_long", "message": "y" * 300} for _ in range(120)}
        error = api.BookApiError(400, "field_invalid", fields=big)
        response = api.error_response(error)
        self.assertLessEqual(len(response.content), api.MAX_ERROR_BODY_BYTES)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("Cookie", response["Vary"])
        self.assertEqual(response["Content-Type"],
                         "application/json; charset=utf-8")
        self.assertIsNone(response.get("ETag"))


# ---------------------------------------------------------------- 409


class ConflictProjectionTests(_Base):
    book_id = "44444444-4444-4444-4444-444444444444"
    voucher_id = "11111111-1111-1111-1111-111111111111"

    def _recover(self, snapshot, *, kind="revision", user=None, loader=None):
        request = RequestFactory().post("/")
        request.user = self.teacher if user is None else user
        if loader is None:
            def loader(actor, book_id, voucher_id):
                self.assertEqual(actor, self.teacher)
                self.assertEqual(str(book_id), self.book_id)
                self.assertEqual(str(voucher_id), self.voucher_id)
                return kind, snapshot
        return api.recover_voucher_conflict(request, book_id=self.book_id,
                                            voucher_id=self.voucher_id,
                                            load_authorized_conflict=loader)

    def _current(self, lines=2, memo="投入资本", documents=1):
        return {
            "id": self.voucher_id,
            "revision": 4, "status": "draft",
            "updated_at": "2026-12-11T21:00:00Z",
            "number": "DZ-001", "date": "2026-12-10",
            "business_id": "22222222-2222-2222-2222-222222222222",
            "memo": memo,
            "document_ids": [f"33333333-3333-3333-3333-{i:012x}"
                             for i in range(documents)],
            "lines": [{"position": i + 1, "account": "1002",
                       "debit": "200.00", "credit": None}
                      for i in range(lines)],
            # Must never be copied:
            "request_key": "secret-key", "creation_fingerprint": "f" * 64,
            "session_id": "secret-session", "book_id": self.book_id,
            "created_at": "2026-12-01T00:00:00Z",
        }

    def test_current_has_exactly_ten_fields(self):
        projected = api.project_current(self._current())
        self.assertEqual(tuple(projected), api.CURRENT_FIELDS)
        self.assertEqual(len(projected), 10)

    def test_forbidden_fields_never_copied(self):
        import json

        projected = api.project_current(self._current())
        rendered = json.dumps(projected, ensure_ascii=False)
        for secret in ("secret-key", "secret-session", self.book_id,
                       "creation_fingerprint", "created_at"):
            self.assertNotIn(secret, rendered)

    def test_typical_two_line_conflict_is_small(self):
        response = self._recover(self._current())
        self.assertEqual(response.status_code, 409)
        import json

        body = json.loads(response.content)
        self.assertEqual(set(body["current"]), set(api.CURRENT_FIELDS))
        self.assertLess(len(response.content), 16384)

    def test_thirty_line_conflict_within_64k(self):
        response = self._recover(self._current(lines=30, memo="摘" * 120, documents=8))
        self.assertEqual(response.status_code, 409)
        self.assertLessEqual(len(response.content), api.MAX_CONFLICT_BODY_BYTES)

    def test_oversized_recovery_field_downgrades_but_stays_409(self):
        response = self._recover(self._current(memo="摘" * 30000))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(_error(response)["code"], "voucher_conflict")
        self.assertEqual(_error(response)["params"], {"current": 4})
        self.assertNotIn("current", json.loads(response.content))
        self.assertLessEqual(len(response.content), api.MAX_ERROR_BODY_BYTES)

    def test_unsafe_current_injection_rejected(self):
        for code in ("voucher_conflict", "voucher_locked", "voucher_discarded",
                     "internal_error", "field_invalid", "voucher_not_found"):
            with self.subTest(code=code):
                @api.guarded_view
                def view(request):
                    raise api.BookApiError(409, code, current=self._current())
                response = view(RequestFactory().get("/"))
                self.assertNotIn("current", json.loads(response.content))
                self.assertEqual(_error(response)["code"], code)

    def test_callback_must_match_both_target_ids_and_conflict_kind(self):
        for key in ("book_id", "id"):
            result = self._recover({**self._current(), key: str(uuid4())})
            self.assertEqual(result.status_code, 404)
            self.assertNotIn("current", json.loads(result.content))
        for kind in ("request_key", "voucher_discarded", "field_invalid", "internal_error"):
            result = self._recover(self._current(), kind=kind)
            self.assertEqual(result.status_code, 500)
            self.assertNotIn("current", json.loads(result.content))

    def test_student_rejected_before_authorization_callback(self):
        with self.assertRaises(api.BookApiError) as caught:
            self._recover(self._current(), user=self.student, loader=self.fail)
        self.assertEqual(caught.exception.code, "not_teacher")

    def test_locked_recovery_accepts_only_ready_snapshot(self):
        ready = self._current()
        ready["status"] = "ready"
        response = self._recover(ready, kind="locked")
        self.assertEqual(json.loads(response.content)["current"]["status"], "ready")
        self.assertEqual(_error(response)["field"], "status")
        invalid = self._recover(self._current(), kind="locked")
        self.assertEqual(invalid.status_code, 409)
        self.assertNotIn("current", json.loads(invalid.content))

    def test_damaged_snapshots_never_return_partial_current(self):
        for changes in (
            {"memo": {"private": "data"}}, {"revision": -1}, {"revision": True},
            {"updated_at": "2026-02-30T00:00:00Z"}, {"date": "2026-02-30"},
            {"number": "!"}, {"business_id": []}, {"status": "discarded"},
            {"document_ids": [{}]}, {"document_ids": self._current()["document_ids"] * 2},
            {"lines": [None]}, {"lines": [{}]}, {"lines": [self._current()["lines"][1]]},
            {"lines": self._current()["lines"] * 16},
            {"lines": [{"position": 1, "account": [], "debit": "1.00", "credit": None}]},
            {"lines": [{"position": 1, "account": "1002", "debit": {}, "credit": None}]},
        ):
            with self.subTest(changes=changes.keys()):
                response = self._recover({**self._current(), **changes})
                self.assertEqual(response.status_code, 409)
                self.assertNotIn("current", json.loads(response.content))
                self.assertIn("重新获取", _error(response)["message"])
                params = None if "revision" in changes else {"current": 4}
                self.assertEqual(_error(response)["params"], params)

    def test_missing_field_downgrades_with_no_fabricated_revision(self):
        snapshot = self._current()
        del snapshot["revision"]
        response = self._recover(snapshot)
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(_error(response)["params"])
        self.assertNotIn("current", json.loads(response.content))

    def test_artificial_valid_many_documents_uses_full_conflict_budget(self):
        snapshot = self._current(lines=30, documents=600)
        response = self._recover(snapshot)
        body = json.loads(response.content)
        self.assertGreater(len(response.content), 16384)
        self.assertLessEqual(len(response.content), 65536)
        self.assertEqual(body["current"]["document_ids"], snapshot["document_ids"])
        self.assertEqual(body["current"]["lines"], snapshot["lines"])

    def test_service_voucher_with_native_types_projects_completely(self):
        from teaching.dynamic_vouchers import create_voucher, read_voucher
        from teaching.test_accounting_books import source_case
        from teaching.test_dynamic_vouchers import new_book, payload_for

        resource, source = source_case(self.teacher, "W1R1-SNAPSHOT")
        book = new_book(self.teacher, resource)
        created = create_voucher(self.teacher, book.pk, uuid4(), payload_for(source), ready=True)

        def load_authorized(actor, book_id, voucher_id):
            stored = read_voucher(actor, book_id, voucher_id)
            return "locked", {**stored, "lines": [
                {**line, "position": position} for position, line in enumerate(stored["lines"], 1)
            ]}

        request = RequestFactory().post("/")
        request.user = self.teacher
        response = api.recover_voucher_conflict(request, book_id=book.pk,
                                                voucher_id=created["id"],
                                                load_authorized_conflict=load_authorized)
        self.assertEqual(response.status_code, 409)
        self.assertLess(len(response.content), api.MAX_ERROR_BODY_BYTES)
        current = json.loads(response.content)["current"]
        self.assertEqual(current["id"], str(created["id"]))
        self.assertEqual(current["revision"], 0)
        self.assertEqual(current["document_ids"], created["document_ids"])
        self.assertEqual(current["date"], created["date"].isoformat())
        self.assertEqual(current["lines"], [
            {**line, "position": index} for index, line in enumerate(created["lines"], 1)
        ])

    def test_conflict_exact_encoded_size_with_serializer_injection(self):
        encode = api._encode_json
        for target in (65535, 65536, 65537):
            def padded(payload):
                raw = encode(payload)
                return raw.ljust(target) if "current" in payload else raw
            with self.subTest(target=target), patch.object(api, "_encode_json", padded):
                response = self._recover(self._current())
                self.assertEqual(response.status_code, 409)
                if target <= 65536:
                    self.assertEqual(len(response.content), target)
                    self.assertIn("current", json.loads(response.content))
                else:
                    self.assertLessEqual(len(response.content), 16384)
                    self.assertNotIn("current", json.loads(response.content))
                    self.assertEqual(_error(response)["params"], {"current": 4})

    def test_discard_conflict_has_no_current(self):
        from teaching.dynamic_vouchers import VoucherDiscarded

        mapped = api.from_validation_error(
            VoucherDiscarded(same_content=False, discarded_at="2026-12-11T01:02:03Z"))
        response = api.error_response(mapped)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("current", json.loads(response.content))
        self.assertEqual(_error(response)["params"], {
            "same_content": False, "discarded_at": "2026-12-11T01:02:03Z",
        })


# ---------------------------------------------------------------- real chain


@override_settings(ROOT_URLCONF=__name__)
class RealRequestChainTests(_Base):
    """Exercises the actual middleware chain with the test-only URLConf."""

    def test_anonymous_get_is_401_json(self):
        response = Client().get("/api/echo/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(_error(response)["code"], "not_authenticated")

    def test_teacher_get_passes(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.get("/api/echo/?page=2&page_size=10")
        self.assertEqual(response.status_code, 200)
        import json

        self.assertEqual(json.loads(response.content),
                         {"page": 2, "page_size": 10})

    def test_student_post_is_403_not_teacher(self):
        client = Client()
        client.force_login(self.student)
        response = client.post("/api/echo/", data="{}",
                               content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(_error(response)["code"], "not_teacher")

    def test_unregistered_method_returns_405_with_allow(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.delete("/api/echo/")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response["Allow"], "GET, POST")
        self.assertEqual(_error(response)["code"], "method_not_allowed")

    def test_head_has_empty_body(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.head("/api/echo/")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.content, b"")

    def test_post_valid_json_round_trip(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.post("/api/echo/", data='{"a":1,"b":[2]}',
                               content_type="application/json")
        self.assertEqual(response.status_code, 200)
        import json

        self.assertEqual(json.loads(response.content)["keys"], ["a", "b"])

    def test_post_without_csrf_still_works_under_test_client(self):
        # The test client is CSRF-exempt by default; the real middleware order
        # is asserted separately below with enforce_csrf_checks.
        client = Client()
        client.force_login(self.teacher)
        self.assertEqual(client.post("/api/echo/", data="{}",
                                     content_type="application/json")
                         .status_code, 200)

    def test_csrf_failure_returns_framework_403_html(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.teacher)
        response = client.post("/api/echo/", data="{}",
                               content_type="application/json")
        self.assertEqual(response.status_code, 403)
        # Framework HTML, not our JSON vocabulary.
        self.assertIn("text/html", response["Content-Type"])

    def test_oversized_query_is_400_json(self):
        client = Client()
        client.force_login(self.teacher)
        payload = "page=1&pad=" + "z" * (4099 - len("page=1&pad="))
        response = client.get(f"/api/echo/?{payload}")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(_error(response)["code"], "invalid_parameters")

    def test_oversized_body_is_413(self):
        client = Client()
        client.force_login(self.teacher)
        body = '{"a":"' + "x" * (65537 - 8) + '"}'
        response = client.post("/api/echo/", data=body,
                               content_type="application/json")
        self.assertEqual(response.status_code, 413)
        self.assertEqual(_error(response)["code"], "payload_too_large")

    def test_duplicate_json_key_is_400(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.post("/api/echo/", data='{"a":1,"a":2}',
                               content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(_error(response)["code"], "duplicate_json_key")

    def test_wrong_content_type_is_415(self):
        client = Client()
        client.force_login(self.teacher)
        response = client.post("/api/echo/", data="{}",
                               content_type="text/plain")
        self.assertEqual(response.status_code, 415)
        self.assertEqual(_error(response)["code"], "unsupported_media_type")

    def test_expired_session_is_401(self):
        client = Client()
        client.force_login(self.teacher)
        client.logout()
        response = client.get("/api/echo/")
        self.assertEqual(response.status_code, 401)


class R1ProjectionTests(_Base):
    def test_fixed_messages_fields_and_headers(self):
        marker = "synthetic-internal-marker"
        fields = {
            marker: {"message": marker}, "lines.30.credit": {"code": "required"},
            "lines.0.debit": {"code": "too_long", "message": marker},
            "document_ids.2": {"code": marker}, "ready": {"message": marker},
        }
        for name in ("resource_id", "version_id", "draft_revision", "expected_revision",
                     "ready", "replay", "account", "debit", "credit"):
            self.assertEqual(api.public_field(name), name)
        error = api.BookApiError(400, "field_invalid", message=marker, fields=fields, headers={
            "Content-Type": "text/html", "Set-Cookie": "x=y", "Location": "/internal",
            "Vary": "X-Test", "Allow": "TRACE", "ETag": "secret", "Last-Modified": "secret",
        })
        response = api.error_response(error)
        self.assertEqual(_error(response)["message"], api.MESSAGES["field_invalid"])
        self.assertEqual(_error(response)["fields"], {
            "lines.0.debit": {"code": "too_long", "message": api.FIELD_MESSAGES["too_long"]},
            "document_ids.2": {"code": "invalid", "message": api.FIELD_MESSAGES["invalid"]},
            "ready": {"code": "invalid", "message": api.FIELD_MESSAGES["invalid"]},
        })
        self.assertNotIn(marker, response.content.decode())
        self.assertEqual(dict(response.headers), {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "private, no-store", "Vary": "Cookie",
        })
        forged = api.error_response(api.BookApiError(405, "method_not_allowed", headers={"Allow": "TRACE"}))
        self.assertNotIn("Allow", forged)
        response["Vary"] = "Accept-Encoding"
        api._apply_common_headers(response)
        self.assertEqual(response["Vary"], "Accept-Encoding, Cookie")

    def test_unknown_direct_error_body_is_minimal(self):
        for code in ("unknown", {}, None):
            error = api.BookApiError(403, code, field="memo", message="private", params={"limit": 1})
            expected = {"code": "internal_error", "message": api.MESSAGES["internal_error"],
                        "field": None, "params": None}
            self.assertEqual(error.as_body(), {"error": expected})
            self.assertEqual(_error(api.error_response(error)), expected)

    def test_parameter_value_domains(self):
        def params(code, values):
            return _error(api.error_response(api.BookApiError(400, code, params=values)))["params"]

        for illegal in ("<em>page</em>", "/private", "\ud800", "x" * 500, ["page"]):
            self.assertIsNone(params("invalid_parameters", {"parameter": illegal}))
        self.assertEqual(params("invalid_parameters", {"parameter": "page"}), {"parameter": "page"})
        self.assertEqual(params("voucher_conflict", {"expected": -1, "current": api.MAX_REVISION,
                                                     "reason": "private"}), {"current": api.MAX_REVISION})
        self.assertIsNone(params("voucher_conflict", {"current": api.MAX_REVISION + 1, "expected": True}))
        self.assertIsNone(params("voucher_discarded", {"discarded_at": "2026-02-30T00:00:00Z", "same_content": 1}))
        self.assertIsNone(params("payload_too_large", {"limit": 65537}))
        self.assertEqual(params("payload_too_large", {"limit": 65536}), {"limit": 65536})
        snapshot = params("snapshot_capacity_exceeded", {
            "scope": "snapshot_accounts", "actual": 4194305, "limit": 4194304, "hint": "private",
        })
        self.assertEqual(snapshot, {"scope": "snapshot_accounts", "actual": 4194305,
                                    "limit": 4194304, "hint": api._CAPACITY_HINT})
        for actual in (-1, 2**100, True):
            self.assertNotIn("actual", params("snapshot_capacity_exceeded", {
                "scope": "snapshot_accounts", "actual": actual, "limit": 4194304,
            }))

    def test_validation_mapping_uses_codes_without_raw_messages(self):
        error = ValidationError({"lines.1.credit": "raw message", "private": "private",
                                 "memo": ValidationError("complicated", code="required")})
        response = api.error_response(api.from_validation_error(error))
        self.assertEqual(_error(response)["fields"], {
            "lines.1.credit": {"code": "invalid", "message": api.FIELD_MESSAGES["invalid"]},
            "memo": {"code": "required", "message": api.FIELD_MESSAGES["required"]},
        })
        for code, field in (("voucher_conflict", "request_key"), ("voucher_request_conflict", "request_key"),
                            ("voucher_conflict", "revision")):
            exc = ValidationError({field: ValidationError("raw", code=code)})
            response = api.error_response(api.from_validation_error(exc))
            self.assertEqual(response.status_code, 409)
            self.assertEqual(_error(response)["field"], field)
            self.assertNotIn("current", json.loads(response.content))
        exc = ValidationError("raw", code="snapshot_capacity_exceeded", params={
            "scope": "snapshot_total", "limit": 8388608, "actual": 8388609,
        })
        response = api.error_response(api.from_validation_error(exc))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(_error(response)["params"]["actual"], 8388609)

    def test_exact_normal_response_sizes_with_serializer_injection(self):
        error = api.BookApiError(400, "field_invalid")
        real_encode = api._encode_json
        for target in (16383, 16384, 16385):
            with self.subTest(target=target), patch.object(
                    api, "_encode_json", lambda payload: real_encode(payload).ljust(target)):
                response = api.error_response(error)
                if target <= 16384:
                    self.assertEqual(len(response.content), target)
                    self.assertEqual(response.status_code, 400)
                else:
                    self.assertEqual(response.status_code, 500)
                    self.assertLessEqual(len(response.content), 16384)

    def test_guarded_resource_scope_matches_unknown_and_unauthorized(self):
        for resource in ("book", "voucher", "attachment", "source"):
            @api.guarded_view(resource=resource)
            def view(request):
                raise PermissionDenied(request.path)
            denial = view(RequestFactory().get("/internal-denial"))
            missing = view(RequestFactory().get("/internal-missing"))
            self.assertEqual(denial.status_code, 404)
            self.assertEqual(denial.content, missing.content)
            self.assertEqual(_error(denial)["code"],
                             "resource_not_found" if resource == "source" else resource + "_not_found")


@override_settings(ROOT_URLCONF=__name__)
class R1RequestTests(_Base):
    def test_django_field_limit_is_real_400_and_identity_runs_first(self):
        from django.conf import settings

        query = "&".join(["x"] * (settings.DATA_UPLOAD_MAX_NUMBER_FIELDS + 1))
        self.assertLessEqual(len(query), 4096)
        url = "/api/echo/?" + query
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url).status_code, 400)
        from teaching.book_api_test_urls import echo
        request = RequestFactory().get(url)
        request.user = self.teacher
        with self.assertRaises(TooManyFieldsSent):
            echo(request)

    def test_ascii_pagination_and_content_length(self):
        for value in ("²", "１", "١", "", "+1", "-1", "1.0", "9" * 300, True):
            with self.subTest(value=value):
                with self.assertRaises(api.BookApiError) as error:
                    api.parse_positive_int(value, field="page", minimum=1, maximum=10)
                self.assertEqual(error.exception.code, "invalid_parameters")
                req = RequestFactory().post("/", b"{}", content_type="application/json")
                req.META["CONTENT_LENGTH"] = value
                with self.assertRaises(api.BookApiError) as error:
                    api.declared_body_length(req)
                self.assertIn(error.exception.code, ("invalid_payload", "payload_too_large"))
        self.client.force_login(self.teacher)
        for value in ("²", "１", "١"):
            self.assertEqual(self.client.get("/api/echo/", {"page": value}).status_code, 400)

    def test_revision_uuid_and_optional_decimal(self):
        from django.db import connection
        from teaching.models import DynamicVoucher

        field = DynamicVoucher._meta.get_field("revision")
        self.assertEqual(connection.ops.integer_field_range(field.get_internal_type())[1], api.MAX_REVISION)
        for value in (0, api.MAX_REVISION):
            self.assertEqual(api.expect_revision({"expected_revision": value}), value)
        for value in (-1, api.MAX_REVISION + 1, True, 0.0, "0", None):
            with self.assertRaises(api.BookApiError):
                api.expect_revision({"expected_revision": value})
        value = uuid4()
        self.assertEqual(api.expect_uuid({"request_key": value.hex.upper()}, "request_key"), value)
        for invalid in ("+" + value.hex[1:], value.hex[:5] + "-" + value.hex[6:],
                        value.hex[:30] + "١٢", value):
            with self.assertRaises(api.BookApiError):
                api.expect_uuid({"request_key": invalid}, "request_key")
        for empty in (None, "", " \t "):
            self.assertIsNone(api.expect_decimal_string(empty, field="debit", allow_blank=True))
        for value in ("0", "0.00", "\n1.00", "1e+3", "１.0"):
            with self.assertRaises(api.BookApiError):
                api.expect_decimal_string(value, field="debit")
        self.assertEqual(api.expect_decimal_string(" \t.25 ", field="debit"), Decimal(".25"))

    def test_body_cached_consumed_and_quoted_utf8(self):
        for content_type in ('application/json; charset="UTF-8"',
                             'APPLICATION/JSON; charset = utf8',
                             'application/json; note="a;b"; charset="utf-8"'):
            req = RequestFactory().post("/", b"{}", content_type=content_type,
                                        HTTP_CONTENT_ENCODING="identity")
            self.assertEqual(req.body, b"{}")
            self.assertEqual(api.read_json_body(req), {})
        req = RequestFactory().post("/", b"{}", content_type="application/json")
        req.read(1)
        with self.assertRaises(api.BookApiError) as error:
            api.read_json_body(req)
        self.assertEqual(error.exception.code, "invalid_payload")

    def test_bounded_stream_and_no_oversize_json_parse(self):
        from io import BytesIO

        def body(size):
            return b'{"a":"' + b"x" * (size - 8) + b'"}'

        for size in (65535, 65536, 65537):
            req = RequestFactory().post("/", body(size), content_type="application/json")
            with patch.object(req, "read", wraps=req.read) as read, patch.object(
                    api, "parse_json_object", wraps=api.parse_json_object) as parse:
                if size <= 65536:
                    self.assertEqual(len(api.read_json_body(req)["a"]), size - 8)
                    read.assert_called_once_with(65537)
                    parse.assert_called_once()
                else:
                    with self.assertRaises(api.BookApiError) as error:
                        api.read_json_body(req)
                    self.assertEqual(error.exception.code, "payload_too_large")
                    read.assert_not_called()
                    parse.assert_not_called()
        req = RequestFactory().post("/", b"{}", content_type="application/json")
        req._stream = BytesIO(body(65537))
        with patch.object(api, "parse_json_object") as parse, self.assertRaises(api.BookApiError) as error:
            api.read_json_body(req)
        self.assertEqual(req._stream.tell(), 65537)
        self.assertEqual(error.exception.code, "payload_too_large")
        parse.assert_not_called()
