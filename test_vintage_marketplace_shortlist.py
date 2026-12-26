"""Offline tests for low-noise, non-Discord vintage lot shortlist."""
import unittest
from datetime import datetime, timezone

from vintage_marketplace_shortlist import pick_title, propose_shortlist, internal_preview

T = datetime(2026, 10, 28, 19, 0, tzinfo=timezone.utc)


def row(ident, title):
    return {"id": ident, "shortDescription": title,
            "itemUrl": f"http://www.tradera.com/item/1001342/{ident}/some-lot"}


class VintageShortlistTests(unittest.TestCase):
    def test_high_value_vintage_title_lots_are_discovery_only(self):
        examples = (
            "Pokemon kort lot vintage WotC 10 st",
            "Pokemon Gym Heroes reverse lot 11 st",
            "Pokemon e-card Expedition Aquapolis holo samling",
            "Pokemon barndomssamling med gamla ex series kort",
            "Stor samling med gamla Pokemonkort",
        )
        for index, title in enumerate(examples, 1):
            with self.subTest(title=title):
                item = pick_title(row(index, title))
                self.assertIsNotNone(item)
                self.assertEqual(item["verification"], "UNVERIFIED")
                self.assertEqual(item["url"].split(":")[0], "https")
                preview = internal_preview(item)
                self.assertFalse(preview["discord_eligible"])
                self.assertIsNone(preview["buy_bid_signal"])

    def test_modern_bulk_sealed_language_and_singles_suppressed(self):
        titles = (
            "Pokemon Fossil Kingler 38/62",
            "Pokemon 151 bulk samling",
            "Pokemon vintage booster box lot",
            "Pokemon VMAX lot samling",
            "Lorcana WotC samling",
            "Pokemon proxy jungle lot",
            "Pokemon samling med blandade kort",  # no vintage proof
            "Pokemon Fossil Egg collection",
            "Pokemon Gym Heroes lot japanska kort",
        )
        for index, title in enumerate(titles, 10):
            with self.subTest(title=title):
                self.assertIsNone(pick_title(row(index, title)))

    def test_morning_agent_vintage_binders_and_special_singles(self):
        examples = (
            ("Pokemon gamla kort i parm", "OLD_COLLECTION"),
            ("Pokemon binder med blandade kort", "POSSIBLE_BINDER"),
            ("Pokemon Aquapolis reverse holo", "VINTAGE_SINGLE"),
            ("Pokemon neo destiny Light Arcanine", "VINTAGE_SINGLE"),
            ("Pokemon Skyridge crystal holo", "VINTAGE_SINGLE"),
            ("Pokemon Gym Heroes reverse lot 11 st", "VINTAGE_LOT"),
        )
        for idx, (title, tier) in enumerate(examples, 500):
            with self.subTest(title=title):
                self.assertEqual(pick_title(row(idx, title))["tier"], tier)

    def test_avoid_individually_priced_or_modern_bulk(self):
        examples = (
            "Pokemon Gym Heroes lot pris per styck",
            "Pokemon gamla kort bulk",
            "Pokemon Aquapolis PSA 9 holo",
            "Pokemon Scarlet Violet pärm modern kort",
            "Pokemon skyridge fake gold star",
            "Pokemon kort - 9st Reverse rare lot - Terapagos Team Rocket's Exeggutor",
            "Pokemon-mappe med næsten komplet base set af Pitch Black",
            "Neo Revelation Pokemonkortsamling",
        )
        for idx, title in enumerate(examples, 600):
            with self.subTest(title=title):
                self.assertIsNone(pick_title(row(idx, title)))

    def test_completion_set_lots_still_pass_broadly(self):
        examples = (
            ("Pokemon Base Set samling 20 kort", "VINTAGE_LOT"),
            ("Pokemon Jungle lot 15 kort", "VINTAGE_LOT"),
            ("Pokemon Fossil samling commons uncommons", "VINTAGE_LOT"),
            ("Pokemon EX Ruby & Sapphire samling", "VINTAGE_LOT"),
            ("Pokemon EX Sandstorm lot", "VINTAGE_LOT"),
            ("Pokemon EX Dragon lot", "VINTAGE_LOT"),
        )
        for idx, (title, tier) in enumerate(examples, 700):
            with self.subTest(title=title):
                self.assertEqual(pick_title(row(idx, title))["tier"], tier)

    def test_non_completion_vintage_lot_needs_quality_signal(self):
        for title in ("Pokemon Neo Revelation samling", "Pokemon Gym Heroes lot 11 st",
                      "Pokemon e-card Expedition Aquapolis samling", "Pokemon Gym Challenge samling"):
            with self.subTest(title=title):
                self.assertIsNone(pick_title(row(720, title)))
        self.assertEqual(
            pick_title(row(721, "Pokemon Neo Revelation holo samling"))["tier"],
            "VINTAGE_LOT",
        )
        self.assertEqual(
            pick_title(row(722, "Pokemon Gym Heroes reverse lot"))["tier"],
            "VINTAGE_LOT",
        )

    def test_invalid_links_and_ids_fail_closed(self):
        self.assertIsNone(pick_title({"id": 1, "shortDescription": "Pokemon Gym Heroes lot",
                                      "itemUrl": "http://tradera.com.evil.invalid/1"}))
        self.assertIsNone(pick_title({"id": True, "shortDescription": "Pokemon WotC lot",
                                      "itemUrl": "https://tradera.com/item/1"}))

    def test_initial_baseline_no_sends(self):
        rows = [row(101, "Pokemon WotC lot"), row(102, "Pokemon Jungle samling")]
        state, selected, baseline = propose_shortlist(rows, now=T)
        self.assertTrue(baseline)
        self.assertEqual(selected, [])
        self.assertEqual(len(state["seen"]), 2)

        after, again, baseline = propose_shortlist(rows, state, T)
        self.assertFalse(baseline)
        self.assertEqual(again, [])
        self.assertEqual(after["sent_at"], [])

    def test_dedupe_and_run_daily_weekly_limits(self):
        state, _, _ = propose_shortlist([row(1, "Pokemon WotC lot")], now=T)
        rows = [row(i, "Pokemon Gym Heroes reverse lot") for i in range(2, 14)]
        state, selected, baseline = propose_shortlist(rows, state, T)
        self.assertFalse(baseline)
        self.assertEqual(len(selected), 6)
        self.assertEqual(len({x["id"] for x in selected}), 6)
        state, again, _ = propose_shortlist(rows, state, T)
        self.assertEqual(again, [])
        more = [row(i, "Pokemon Aquapolis holo samling") for i in range(20, 30)]
        state, later, _ = propose_shortlist(more, state, T)
        self.assertEqual(later, [])
        tomorrow = datetime(2026, 10, 29, 19, tzinfo=timezone.utc)
        state, picked, _ = propose_shortlist([row(i, "Pokemon Fossil samling")
                                                for i in range(50, 60)], state, tomorrow)
        self.assertEqual(len(picked), 6)
        days_later = datetime(2026, 10, 30, 19, tzinfo=timezone.utc)
        state, picked, _ = propose_shortlist([row(i, "Pokemon WotC samling")
                                                for i in range(70, 80)], state, days_later)
        self.assertEqual(len(picked), 6)

    def test_no_secret_or_purchase_fields_in_preview(self):
        candidate = pick_title(row(789, "Pokemon Gym Challenge holo samling"))
        candidate["private_secret"] = "DO_NOT_LEAK"
        payload = internal_preview(candidate)
        self.assertNotIn("DO_NOT_LEAK", str(payload))
        self.assertNotIn("price", str(payload).lower())
        self.assertEqual(payload["status"], "UNVERIFIED_MANUAL_REVIEW")


    def test_balances_lots_and_singles(self):
        state, _, _ = propose_shortlist([row(1, "Pokemon WotC lot")], now=T)
        rows = [
            row(100+i, "Pokemon Gym Heroes reverse lot 10 st") for i in range(8)
        ] + [
            row(200+i, "Pokemon Aquapolis reverse holo") for i in range(8)
        ]
        state, selected, _ = propose_shortlist(rows, state, T)
        self.assertEqual(len(selected), 6)
        tiers = [x["tier"] for x in selected]
        self.assertGreaterEqual(tiers.count("VINTAGE_SINGLE"), 3)
        self.assertGreaterEqual(len([x for x in tiers if x != "VINTAGE_SINGLE"]), 3)

    def test_unselected_candidates_are_not_marked_seen(self):
        state, _, _ = propose_shortlist([row(1, "Pokemon WotC lot")], now=T)
        rows = [row(i, "Pokemon Gym Heroes reverse lot") for i in range(10, 20)]
        state, selected, _ = propose_shortlist(rows, state, T)
        selected_ids = {x["id"] for x in selected}
        held_back = {str(i) for i in range(10, 20)} - selected_ids
        self.assertTrue(held_back)
        self.assertTrue(all(i not in state["seen"] for i in held_back))


if __name__ == "__main__":
    unittest.main()
