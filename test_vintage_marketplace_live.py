"""Vintage Finder Light offline tests; mocked official APIs and Discord only."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from vintage_marketplace_live import (
    image_url, enrich, get_details, prepare, payload, publish, read_state
)

NOW = datetime(2026, 10, 29, 7, tzinfo=timezone.utc)


def item(i, title="Pokemon Gym Heroes reverse lot 11 st"):
    return {"id": i, "shortDescription": title,
            "itemUrl": f"http://www.tradera.com/item/1001342/{i}/old-lot"}


def details(i, price=123):
    return {
        "id": i, "shortDescription": "Pokemon Gym Heroes reverse lot 11 st",
        "status": {"ended": False},
        "endDate": (NOW + timedelta(days=1)).isoformat(),
        "numberOfImages": 4,
        "detailedImageLinks": [{"url": "http://img.tradera.net/images/safe.jpeg"}],
        "nextBid": price,
    }


def response(obj):
    r = Mock(status_code=200)
    r.json.return_value = obj
    r.raise_for_status.return_value = None
    return r


def search_transport(url, **kwargs):
    return response({"items": [item(100), item(101), item(102)],
                     "errors": []})


class LightLiveTests(unittest.TestCase):
    def test_bootstrap_marks_seen_and_produces_zero_discord(self):
        calls = Mock()
        state = {"version": 1, "initialized": False, "seen": {}, "sent_at": []}
        after, selected, count, baseline = prepare(
            " APP\n", " KEY\n", state, NOW,
            search_transport=search_transport, detail_transport=calls)
        self.assertTrue(baseline)
        self.assertEqual(selected, [])
        self.assertEqual(count, 3)
        self.assertEqual(len(after["seen"]), 3)
        calls.assert_not_called()

    def test_new_items_capped_and_duplicates_do_not_realert(self):
        s = {"version": 1, "initialized": True, "seen": {},
             "sent_at": []}
        client = Mock(side_effect=lambda url, **kwargs:
                      response(details(int(url.rsplit("/", 1)[-1]))))
        s, selected, _, baseline = prepare(
            "APP", "KEY", s, NOW,
            search_transport=search_transport, detail_transport=client)
        self.assertFalse(baseline)
        self.assertLessEqual(len(selected), 3)
        self.assertEqual(len(selected), 3)
        self.assertEqual({x["price_label"] for x in selected}, {"Næste bud"})
        self.assertEqual({x["image"] for x in selected},
                         {"https://img.tradera.net/images/safe.jpeg"})
        self.assertTrue(all(x["verification"] == "UNVERIFIED" for x in selected))
        _, repeated, _, _ = prepare(
            "APP", "KEY", s, NOW,
            search_transport=search_transport, detail_transport=client)
        self.assertEqual(repeated, [])

    def test_prevents_invalid_images_expired_and_unpriced(self):
        candidate = {"id": "100", "title": "Pokemon Gym Heroes reverse lot 11 st",
                     "url": "https://www.tradera.com/item/1001342/100",
                     "tier": "VINTAGE_LOT", "verification": "UNVERIFIED"}
        self.assertIsNotNone(enrich(candidate, details(100), NOW))
        for changed in (
            {"status": {"ended": True}},
            {"endDate": (NOW - timedelta(days=1)).isoformat()},
            {"nextBid": None, "openingBid": None, "buyItNowPrice": None},
            {"nextBid": "NaN"},
            {"detailedImageLinks": [{"url": "https://evil.invalid/a.png"}],
             "thumbnailLink": "https://evil.invalid/b.png"},
            {"id": 999},
            {"shortDescription": "Pokemon unrelated listing"},
            {"numberOfImages": 0, "detailedImageLinks": [], "imageLinks": [],
             "thumbnailLink": ""},
            {"endDate": "2026-10-28T07:00:00"},
        ):
            with self.subTest(changed=changed):
                self.assertIsNone(enrich(candidate, {**details(100), **changed}, NOW))
        # The Tradera detail API can return endDate without an offset.
        self.assertIsNotNone(enrich(
            candidate, {**details(100), "endDate": "2026-10-30T07:00:00"}, NOW))
        self.assertEqual(image_url("https://img.tradera.net.evil.invalid/a"), "")

    def test_discord_requires_verified_destination_and_existing_reservation(self):
        candidate = {"id": "100", "title": "Pokemon Gym Heroes reverse lot 11 st",
                     "url": "https://www.tradera.com/item/1001342/100",
                     "tier": "VINTAGE_LOT", "verification": "UNVERIFIED"}
        selected = enrich(candidate, details(100), NOW)
        reservation = { "version": 1, "seen": {"100": NOW.isoformat()},
                        "sent_at": [], "initialized": True}
        good_get = Mock(return_value=response({"channel_id": "1540094708439711904"}))
        post = Mock(return_value=Mock(status_code=204))
        result = publish([selected], reservation,
                         "https://discord.com/api/webhooks/123456789/opaqueSecretToken12345",
                         NOW, verify_transport=good_get, send_transport=post)
        self.assertEqual(result, 1)
        self.assertEqual(post.call_count, 1)
        _, kwargs = post.call_args
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["json"]["embeds"][0]["title"].split(" · ")[1],
                         "UDVALGT FUND")
        self.assertIn("ikke et købsråd", kwargs["json"]["embeds"][0]["description"])
        post.reset_mock()
        wrong = Mock(return_value=response({"channel_id": "999"}))
        with self.assertRaises(RuntimeError):
            publish([selected], reservation,
                    "https://discord.com/api/webhooks/123456789/opaqueSecretToken12345",
                    NOW, verify_transport=wrong, send_transport=post)
        post.assert_not_called()
        missing = {"version": 1, "seen": {}, "sent_at": []}
        self.assertEqual(publish([selected], missing, "invalid", NOW,
                                 send_transport=post), 0)
        post.assert_not_called()

    def test_read_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            with self.assertRaises(ValueError):
                read_state(path)
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_state(path)

    def test_payload_rejects_unapproved_statuses(self):
        candidate = enrich(
            {"id": "100", "title": "Pokemon Gym Heroes reverse lot 11 st",
             "url": "https://www.tradera.com/item/1001342/100",
             "tier": "VINTAGE_LOT", "verification": "UNVERIFIED"},
            details(100), NOW)
        self.assertIn("UDVALGT FUND", payload(candidate)["embeds"][0]["title"])
        self.assertEqual(payload(candidate)["embeds"][0]["color"], 0x95A5A6)
        with self.assertRaises(ValueError):
            payload({**candidate, "verification": "BUY"})
        with self.assertRaises(ValueError):
            payload({**candidate, "tier": "SINGLE"})


if __name__ == "__main__":
    unittest.main()


class V4CompatibilityTests(unittest.TestCase):
    def test_v4_price_fields_work_without_specified_flags(self):
        candidate = {"id": "100", "title": "Pokemon Gym Heroes reverse lot 11 st",
                     "url": "https://www.tradera.com/item/1001342/100",
                     "tier": "VINTAGE_LOT", "verification": "UNVERIFIED"}
        d = details(100, 77)
        self.assertNotIn("nextBidSpecified", d)
        item = enrich(candidate, d, NOW)
        self.assertIsNotNone(item)
        self.assertEqual(item["price_label"], "Næste bud")
        self.assertEqual(item["price_sek"], "77")

    def test_fixed_price_is_supported_by_same_api_pipeline(self):
        candidate = {"id": "100", "title": "Pokemon Aquapolis reverse holo",
                     "url": "https://www.tradera.com/item/1001342/100",
                     "tier": "VINTAGE_SINGLE", "verification": "UNVERIFIED"}
        d = details(100, 123)
        d["shortDescription"] = candidate["title"]
        d["nextBid"] = None
        d["buyItNowPrice"] = 45
        item = enrich(candidate, d, NOW)
        self.assertIsNotNone(item)
        self.assertEqual(item["price_label"], "Køb nu")
        self.assertEqual(item["price_sek"], "45")


class SingleValueGateTests(unittest.TestCase):
    def test_expensive_unvalued_buy_now_single_is_blocked(self):
        from vintage_marketplace_live import single_value_gate
        item = {
            "tier": "VINTAGE_SINGLE",
            "price_sek": "900",
            "price_label": "Køb nu",
        }
        allowed, reason = single_value_gate(item)
        self.assertFalse(allowed)
        self.assertEqual(reason, "unvalued_buy_now_too_high")

    def test_cheap_unvalued_single_can_still_alert(self):
        from vintage_marketplace_live import single_value_gate
        item = {
            "tier": "VINTAGE_SINGLE",
            "price_sek": "80",
            "price_label": "Køb nu",
        }
        allowed, reason = single_value_gate(item)
        self.assertTrue(allowed)
        self.assertEqual(reason, "cheap_unvalued_single")

    def test_cm_reference_uses_lower_of_trend_and_avg30(self):
        from vintage_marketplace_live import single_value_gate
        item = {
            "tier": "VINTAGE_SINGLE",
            "price_sek": "100",
            "price_label": "Køb nu",
            "cm_trend_eur": "30",
            "cm_avg30_eur": "25",
            "eur_dkk": "7.46",
            "sek_dkk": "0.68",
        }
        allowed, reason = single_value_gate(item)
        self.assertTrue(allowed)
        self.assertEqual(reason, "cm_value_gate")
        self.assertEqual(item["cm_reference_eur"], "25")

    def test_cm_reference_blocks_overpriced_single(self):
        from vintage_marketplace_live import single_value_gate
        item = {
            "tier": "VINTAGE_SINGLE",
            "price_sek": "400",
            "price_label": "Køb nu",
            "cm_trend_eur": "20",
            "cm_avg30_eur": "18",
            "eur_dkk": "7.46",
            "sek_dkk": "0.68",
        }
        allowed, reason = single_value_gate(item)
        self.assertFalse(allowed)
        self.assertEqual(reason, "cm_value_gate")
