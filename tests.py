"""Run them in this folder with: python3 -m unittest

They need no network and no key.
"""
import contextlib
import gzip
import io
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import price_alerts as program

README = (program.HERE / "README.md").read_text(encoding="utf-8")
FOUR = ["Bet365", "Sky Bet", "Coral", "Betfred"]
SECRETS = {"ODDSRELAY_KEY": "or_live_SeCrEt123", "DISCORD_WEBHOOK_URL": "https://discord.test/api/webhooks/42/HoOk",
           "TELEGRAM_BOT_TOKEN": "77:BoT", "TELEGRAM_CHAT_ID": "-100555"}


def race(prices, id="r1", off="2026-12-12 14:25", course="Cheltenham"):
    """A race as one look finds it. prices is {bookmaker: {horse: price}}."""
    return {"id": id, "name": f"{off[11:]} {course}", "off": off, "course": course,
            "horses": {program.same(horse): horse for book in prices.values() for horse in book},
            "prices": {who: {program.same(horse): price for horse, price in book.items()} for who, book in prices.items()}}


def at_all(**horses):
    return {who: {name.replace("_", " "): price for name, price in horses.items()} for who in FOUR}


def written(*lines):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "alerts.txt"
        path.write_text("\n".join(lines), encoding="utf-8")
        return program.read_lines(path)


def looks(line, *boards, mine=()):
    """What each look says about one line."""
    seen, said = {"first": {}, "horses": {}, "missing": [], "told": []}, []
    line, = written(line)
    (_, horse), = program.find(line.who, [race(boards[0])])
    for board in boards:
        new = program.alerts(race(board), [(line, horse)], seen, mine)
        seen["told"] += new
        said.append(list(new.values()))
    return said


class WhatSetsOffAnAlert(unittest.TestCase):
    def test_a_price_or_better_is_said_once(self):
        up = {**at_all(Calico=3.0), "Coral": {"Calico": 3.5}, "Bet365": {"Calico": 3.5}}
        self.assertEqual(looks("Calico at 3.5 or better", at_all(Calico=3.0), up, up, at_all(Calico=3.0), up), [
            [], ["Calico, 14:25 Cheltenham: 3.50 at Bet365, Coral. Your line: Calico at 3.5 or better"], [], [], []])

    def test_one_price_written_in_three_ways(self):
        for price, said in [(2.375, 1), (2.38, 1), (2.37, 1), (2.36, 0)]:
            self.assertEqual(len(looks("Calico 11/8 or better", at_all(Calico=price))[0]), said, price)

    def test_one_wrong_price_sets_nothing_off(self):
        wrong = {**at_all(Calico=6.0), "Coral": {"Calico": 8.0}}
        self.assertEqual(looks("Calico at 7.0 or better", wrong), [[]])
        self.assertIn("6.00 at Bet365, Betfred, Sky Bet.", looks("Calico at 6.0 or better", wrong)[0][0])  # the others stand
        self.assertIn("8.00 at Betfred, Coral.", looks("Calico at 7.0 or better", {**wrong, "Betfred": {"Calico": 8.0}})[0][0])
        self.assertIn("7.00 at Coral.", looks("Calico at 7.0 or better", {**wrong, "Coral": {"Calico": 7.0}})[0][0])
        self.assertEqual(looks("Calico at 7.0 or better", {"Coral": {"Calico": 8.0}}), [[]])  # nobody to judge it by
        # and a fall: one bookmaker of four, then one of two
        self.assertEqual(looks("Calico falls 15%", at_all(Calico=6.0), {**at_all(Calico=6.0), "Coral": {"Calico": 1.5}})[1], [])
        two = {"Coral": {"Calico": 6.0}, "Bet365": {"Calico": 6.0}}
        self.assertEqual(looks("Calico falls 15%", two, {**two, "Coral": {"Calico": 1.5}})[1], [])

    def test_your_bookmakers_are_judged_by_all_of_them(self):
        prices = {**at_all(Calico=6.0), "Coral": {"Calico": 7.0}, "Betfred": {"Calico": 7.0}}
        self.assertEqual(looks("Calico at 7.0 or better", prices, mine={"Sky Bet"}), [[]])
        self.assertIn("7.00 at Coral. ", looks("Calico at 7.0 or better", prices, mine={"Coral", "Sky Bet"})[0][0])

    def test_a_fall_is_counted_from_the_first_price(self):
        said = looks("Calico falls by 15 per cent", at_all(Calico=10.0), at_all(Calico=9.0), at_all(Calico=8.5), at_all(Calico=5.0))
        self.assertEqual(said, [[], [], [
            "Calico, 14:25 Cheltenham: down 15%, from 10.00 to 8.50, the middle price of 4 bookmakers."], []])

    def test_a_price_missing_from_one_look_is_no_move(self):
        some = {who: {"Calico": price} for who, price in zip(FOUR, [10.0, 10.0, 8.0, 8.0])}
        left = {"Coral": {"Calico": 8.0}, "Betfred": {"Calico": 8.0}}  # the middle of what is left is lower
        self.assertEqual(looks("Calico falls 5%", some, left, some), [[], [], []])
        self.assertEqual(looks("Calico at 9.0 or better", some, left, some)[1:], [[], []])
        # and it is still counted from its own first price when it comes back
        self.assertEqual(len(looks("Calico falls 15%", some, left, at_all(Calico=6.0))[2]), 1)

    def test_a_horse_that_comes_out_is_said_in_words(self):
        there, gone = at_all(Calico=3.0, Red_Rum=4.0), at_all(Red_Rum=4.0)
        words = "Calico, 14:25 Cheltenham: it has most likely come out of the race. None of the 4 bookmakers here still prices it."
        self.assertEqual(looks("Calico at 9.0 or better", there, gone, gone, gone), [[], [], [words], []])
        self.assertEqual(looks("Calico at 9.0 or better", there, gone, there, gone), [[], [], [], []])  # missing from one look
        self.assertEqual(looks("Cheltenham falls 50%", there, gone, gone), [[], [], [words]])
        self.assertIn("1 of the 4 bookmakers here still prices it.",
                      looks("Calico falls 50%", there, *[{**gone, "Coral": {"Calico": 3.0, "Red Rum": 4.0}}] * 2)[2][0])
        spelt = {**at_all(Macao=3.0, Red_Rum=4.0), "Coral": {"Macau": 3.0, "Red Rum": 4.0}}  # one bookmaker's own spelling
        self.assertEqual(looks("Cheltenham falls 50%", spelt, spelt, spelt), [[], [], []])

    def test_the_cut_that_follows_a_horse_coming_out_is_no_fall(self):
        there = at_all(Favourite=2.0, Calico=4.0, Red_Rum=4.0)  # half of the prices are on Favourite: 4.0 becomes 2.0
        self.assertEqual(looks("Calico falls 15%", there, at_all(Calico=2.0, Red_Rum=2.0))[1], [])
        two = {who: {"Calico": 2.0, "Red Rum": 2.0} for who in FOUR[:2]}  # the first two bookmakers to open the race again
        self.assertEqual(looks("Calico falls 15%", there, two)[1], [])
        self.assertEqual(looks("Calico falls 15%", there, at_all(Calico=1.5, Red_Rum=2.6))[1], [
            "Calico, 14:25 Cheltenham: down 25%, from 4.00 to 1.50, the middle price of 4 bookmakers. "
            "What came off when another horse came out isn't counted."])


class YourLines(unittest.TestCase):
    day = [race(at_all(**{"We're Red And Blue": 2.75, "Red Rum": 4.0, "The Air": 5.0})),
           race(at_all(**{"Red Marauder": 9.0, "Calico (IRE)": 3.0}), "r2", "2026-12-12 15:00"),
           race(at_all(**{"Calico": 4.0, "Say When": 7.0}), "r3", "2026-12-13 14:25", "Down Royal")]

    def fits(self, who):
        return [(found["id"], horse) for found, horse in program.find(who, self.day)]

    def test_a_name_as_people_type_it(self):
        for who in ["We're Red And Blue", "were red and blue", "WE\u2019RE RED & BLUE", "Were Red And Blue (IRE)", "red and blue",
                    "We're Red And Blue 14:25", "were red and blue in the 2.25 at Cheltenham", "red & blue saturday"]:
            self.assertEqual(self.fits(who), [("r1", "wereredandblue")], who)
        self.assertEqual(self.fits("the air"), [("r1", "theair")])
        for who in ["15:00", "3.00 Cheltenham", "the 3:00 at Cheltenham", "Sat 15:00 Cheltenham"]:
            self.assertEqual(self.fits(who), [("r2", None)], who)
        self.assertEqual(self.fits("2.25 Down Royal"), [("r3", None)])
        for who in ["Sunday 15:00 Cheltenham", "16:00 Cheltenham", "Red Run", "Red", "Kelso"]:
            self.assertEqual(self.fits(who), [], who)

    def test_two_that_fit_are_asked_about(self):
        for who, shown in [("Calico", ["Calico (IRE), Saturday 15:00 Cheltenham", "Calico, Sunday 14:25 Down Royal"]),
                           ("Cheltenham", ["  Saturday 14:25 Cheltenham", "  Saturday 15:00 Cheltenham"]),
                           ("14:25", ["  Saturday 14:25 Cheltenham", "  Sunday 14:25 Down Royal"])]:
            with self.assertRaises(SystemExit) as stop:
                program.point(written(f"{who} falls 10%"), self.day)
            for words in [*shown, "fits 2", "Which one do you mean?"]:
                self.assertIn(words, str(stop.exception))
        for who in ["Calico sunday", "Calico 2.25", "Calico Down Royal"]:
            self.assertEqual(self.fits(who), [("r3", "calico")], who)

    def test_a_name_that_is_not_there(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), mock.patch("price_alerts.say", print):
            watch = program.point(written("Red Run at 5.0 or better", "Say When at 8.0 or better"), self.day)
        self.assertIn("No race to come here has 'Red Run'. Did you mean Red Rum?", said.getvalue())
        self.assertEqual([horse for _, about in watch.values() for _, horse in about], ["saywhen"])

    def test_how_a_line_can_be_written(self):
        for text, who, price, fall in [
                ("Calico at 8.0 or better", "Calico", 8, 0), ("Calico 7/1 or better", "Calico", 8, 0),
                ("tell me when Calico is at 8 or better", "Calico", 8, 0), ("Say When, 8.0+", "Say When", 8, 0),
                ("Calico: 15/8 or more  # my note", "Calico", 2.875, 0), ("Calico falls by 15 per cent.", "Calico", 0, 15),
                ("Calico when it drops 7.5%", "Calico", 0, 7.5), ("14:25 Cheltenham falls 20 percent", "14:25 Cheltenham", 0, 20)]:
            line, = written("# a note", "", text)
            self.assertEqual((line.who, line.price, line.fall), (who, price, fall), text)
        for text in ["Calico", "Calico is short", "Calico at 1.0 or better", "Calico falls 100%", "Calico at 8.0", SECRETS["ODDSRELAY_KEY"]]:
            with self.assertRaises(SystemExit) as stop:
                written("Calico at 8.0 or better", text)
            self.assertIn("Line 2 of alerts.txt can't be read", str(stop.exception))
            self.assertNotIn("SeCrEt", str(stop.exception))
        with self.assertRaisesRegex(SystemExit, "nothing in alerts.txt"):
            written("# only a note")


def run(*options, env=None):
    """What the program prints, and the words it stopped with if it did."""
    out, stopped = io.StringIO(), ""
    with mock.patch.dict(os.environ, {**dict.fromkeys(SECRETS, ""), **(env or {})}), contextlib.redirect_stdout(out):
        with contextlib.redirect_stderr(out), mock.patch("price_alerts.say", print):
            try:
                program.main(list(options))
            except (SystemExit, program.Later) as stop:
                stopped = str(stop)
    return out.getvalue() + stopped


class TheRecordedDay(unittest.TestCase):
    """The lines are the ones that the README shows, so your own alerts.txt changes nothing here."""
    shown = re.search(r"```sh\npython3 price_alerts.py\n```\n+```\n(.*?)```", README, re.S).group(1)

    def setUp(self):
        lines = written(*re.findall(r"^  (.+?)  ->", self.shown, re.M))
        for target, value in [("read_lines", lambda path: lines), ("save", self.fail), ("send", self.fail)]:
            patch = mock.patch(f"price_alerts.{target}", value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_readme_shows_what_it_prints(self):
        self.assertEqual(run(), self.shown)
        self.assertEqual(run("--recording", env=SECRETS), self.shown)

    def test_the_file(self):
        first = next(program.recorded())[1]
        there = {who for found in first for who in found["prices"]}
        self.assertEqual((len(first), len(there)), (40, 18))
        self.assertLessEqual({program.same(who) for who in there}, {program.same(key) for key in program.BOOKMAKERS})
        self.assertFalse([who for who in there if "betfair" in who.lower()])
        self.assertTrue(all(found["off"][11:] > now[11:] for now, races in program.recorded() for found in races))

    def test_your_own_bookmakers(self):
        self.assertIn("3.75 at Coral. ", run("--bookmakers", "coral, SKY BET"))
        self.assertIn("One of those bookmakers isn't here. These are: 10bet, 888sport,", run("--bookmakers", "nobody"))
        printed = run(SECRETS["ODDSRELAY_KEY"])
        self.assertIn("If you typed your key, leave it out", printed)
        self.assertNotIn("SeCrEt", printed)


class Live(unittest.TestCase):
    """The API, Discord and Telegram are played by reply(). Time only moves when the program waits."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.now = Path(folder.name), datetime(2026, 12, 28, 14, 0)
        self.asked, self.posts, self.cost, self.trouble, self.damaged, self.post_status = [], [], 1, {}, "", 200
        self.ids = {"r1": "r1", "r2": "r2"}
        self.offs = {"r1": "14:05", "r2": "14:08"}
        self.board = lambda clock: {"Calico": 3.5 if clock >= "14:02" else 3.0, "Red Rum": 4.0}
        self.write("Calico at 3.5 or better")
        for target, value in [("HERE", self.folder), ("MEMORY", self.folder / "memory.json"), ("urlopen", self.reply),
                              ("clock", lambda: f"{self.now:%Y-%m-%d %H:%M}"), ("time.sleep", self.sleep)]:
            patch = mock.patch(f"price_alerts.{target}", value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, *lines):
        (self.folder / "alerts.txt").write_text("\n".join(lines), encoding="utf-8")

    def sleep(self, seconds):
        self.assertGreaterEqual(seconds, 1)
        self.now += timedelta(seconds=seconds)
        if self.now > datetime(2026, 12, 28, 18, 0):
            raise AssertionError("it should have stopped at the off")

    def reply(self, request, data=None, timeout=None, context=None):
        address, clock = urlsplit(request.full_url), f"{self.now:%H:%M}"
        if address.hostname != "api.oddsrelay.io":
            self.posts.append((clock, request.full_url, json.loads(request.data), request.get_header("User-agent")))
            if self.post_status != 200:
                raise HTTPError(request.full_url, self.post_status, "no", {}, io.BytesIO(b"{}"))
            return mock.MagicMock()
        query = {name: value[0] for name, value in parse_qs(address.query).items()}
        self.asked.append((clock, address.path, query, request.get_header("If-none-match")))
        self.assertEqual(request.get_header("Authorization"), "Bearer " + SECRETS["ODDSRELAY_KEY"])
        self.assertEqual(request.get_header("Accept-encoding"), "gzip")  # the API turns away a call without it
        self.assertNotIn("SeCrEt", request.full_url)
        status, cost, body = self.trouble.get(clock, 200), 0, None
        if status == "down":
            raise URLError("no route")
        if status != 200:
            body = {"error": {"message": "In the API's words.", "request_id": "r", "cost": 5, "remaining": 2}}
        elif address.path == "/v2/bookmakers":
            body = {"data": [{"key": program.same(who).replace("skybet", "sky_bet"), "name": who, "is_exchange": who == "Smarkets"}
                             for who in [*FOUR, "Betfair Sportsbook", "Smarkets"]]}
        elif query.get("quote"):
            body = {"cost": self.cost, "remaining": 50000}
        else:
            asked = query.get("eventIds", "r1,r2").split(",")
            body = [{"id": self.ids[id], "previous_ids": [id] if self.ids[id] != id else [], "venue": venue,
                     "commence_time": f"2026-12-28T{self.offs[id]}:00Z", "bookmakers": [
                         {"key": key, "markets": [{"key": "outright_winner", "outcomes": [
                             {"name": f"{horse}{'' if id == 'r1' else ' Two'}", "price": price}
                             for horse, price in self.board(clock).items()]}]} for key in query["bookmakers"].split(",")]}
                    for id, venue in [("r1", "Leicester"), ("r2", self.abroad if self.offs["r2"] == "14:06" else "Chepstow")]
                    if (id in asked or self.ids[id] in asked) and self.board(clock)]  # a race with no prices isn't sent
            cost = self.cost
        headers = {"Content-Encoding": "gzip", "X-Tokens-Cost": str(cost), "ETag": f'"{hash(json.dumps(body))}"'}
        if cost and request.get_header("If-none-match") == headers["ETag"]:
            status, body, headers["X-Tokens-Cost"] = 304, None, "0"
        reply = mock.MagicMock(status=status, headers=headers)
        packed = gzip.compress(json.dumps(body).encode()) if body is not None else b""
        reply.read.return_value = packed[:12] + b"\xff" * 12 if status == 200 and self.damaged == clock else packed
        reply.__enter__.return_value = reply
        return reply

    def run_live(self, *options, **env):
        return run(*options, env={"ODDSRELAY_KEY": SECRETS["ODDSRELAY_KEY"], **env})

    def reads(self):
        return [ask for ask in self.asked if ask[1] == "/v2/odds/raw" and "quote" not in ask[2]]

    def kept(self):
        return json.loads((self.folder / "memory.json").read_text())

    def test_from_the_start_to_the_off(self):
        printed = self.run_live()
        self.assertEqual(printed.count("Calico, Mon 14:05 Leicester: 3.50 at "), 1)  # once, though it stood for three looks
        self.assertIn("14:02  Calico, Mon 14:05 Leicester: 3.50 at Bet365, Betfred, Coral and 1 more.", printed)
        self.assertIn("14:05  Mon 14:05 Leicester is off, so there is no more about it.", printed)
        self.assertIn("1 alert. Data, not advice", printed)
        # every read names its bookmakers and its market, and asks for the bare reply. The first one finds the horses
        reads = self.reads()
        self.assertEqual(reads[0][2], {"region": "uk", "sports": "horse_racing", "markets": "outright_winner", "format": "bare",
                                       "bookmakers": "bet365,sky_bet,betfred"})
        for _, _, query, _ in reads[1:]:
            self.assertEqual(query, {**reads[0][2], "bookmakers": "bet365,sky_bet,betfred,coral", "eventIds": "r1"})
        self.assertEqual([clock for clock, *_ in reads], ["14:00", "14:00", "14:01", "14:02", "14:03", "14:04"])  # none at the off
        self.assertEqual([bool(etag) for *_, etag in reads], [False, False, True, True, True, True])
        self.assertEqual(self.kept()["spent"], {"2026-12-28": 3})  # the search, the first look and the one change

    def test_your_own_bookmakers_do_not_hide_a_race(self):
        printed = self.run_live("--bookmakers", "coral, betfred, sky bet")  # they may open it after the first three do
        self.assertEqual(self.reads()[0][2]["bookmakers"], "bet365,sky_bet,betfred")
        self.assertIn("Not on the API's UK list just now, so left out: paddy_power, william_hill, ", printed)

    def test_the_price_of_a_look_comes_before_the_first_one(self):
        said = []
        with mock.patch("builtins.print", lambda *words, **_: said.append((" ".join(map(str, words)), len(self.reads())))):
            with contextlib.suppress(SystemExit), mock.patch.dict(os.environ, SECRETS):
                program.say, say = print, program.say
                try:
                    program.main([])
                finally:
                    program.say = say
        reads = {words.split(":")[0].strip(): reads for words, reads in said}
        self.assertEqual((reads["Tokens to find your horses"], reads["Tokens for one look"]), (0, 1))
        words = next(words for words, _ in said if words.startswith("Tokens for one look"))
        self.assertIn("Tokens for one look: 1, or none when no price has changed. It looks every 60 seconds", words)
        self.assertIn("until 14:05 on Monday, for 5 tokens at most. Your limit is 1000 a day.", " ".join(words.split()))

    def test_a_restart_repeats_nothing_and_keeps_the_first_prices(self):
        self.write("Calico at 3.5 or better", "Red Rum falls 15%")
        self.board = lambda clock: {"Calico": 3.5, "Red Rum": 4.0 if clock < "14:01" else 3.6 if clock < "14:03" else 3.4}
        self.trouble = {"14:02": 401}  # it stops here
        self.assertIn("Calico, Mon", self.run_live())
        self.trouble, self.now = {}, datetime(2026, 12, 28, 14, 2)
        again = self.run_live()
        self.assertNotIn("3.50 at", again)
        self.assertIn("Red Rum, Mon 14:05 Leicester: down 15%, from 4.00 to 3.40, ", again)
        self.now = datetime(2026, 12, 28, 14, 4)
        self.assertIn("0 alerts.", self.run_live())

    def test_a_stop_between_two_alerts(self):
        self.write("Calico at 3.5 or better", "Red Rum at 4.0 or better")
        self.board = lambda clock: {"Calico": 3.5, "Red Rum": 4.0}
        real = program.send
        with mock.patch("price_alerts.send", lambda words: real(words) if "Red Rum" not in words else self.fail("stop")):
            with self.assertRaises(AssertionError):
                self.run_live()
        again = self.run_live()
        self.assertNotIn("Calico, Mon", again.split("Now it says nothing")[1])
        self.assertIn("Red Rum, Mon 14:05 Leicester: 4.00", again)

    def test_a_race_that_is_put_back_while_it_watches(self):
        def board(clock):
            self.offs["r1"] = "14:05" if clock < "14:03" else "14:09"
            return {"Calico": 3.5 if clock >= "14:07" else 3.0, "Red Rum": 4.0}
        self.board = board
        printed = self.run_live()
        self.assertIn("14:07  Calico, Mon 14:09 Leicester: 3.50", printed)
        self.assertIn("14:09  Mon 14:09 Leicester is off", printed)

    def test_a_horse_that_is_gone_at_the_first_look(self):
        self.board = lambda clock: {"Calico": 3.0, "Red Rum": 4.0} if len(self.reads()) == 1 else {"Red Rum": 4.0}
        self.assertIn("14:01  Calico, Mon 14:05 Leicester: it has most likely come out of the race.", self.run_live())

    def test_two_events_that_became_one_and_a_race_that_is_put_back(self):
        self.trouble = {"14:03": 401}
        self.run_live()
        self.trouble, self.ids["r1"], self.now, self.offs["r1"] = {}, "r9", datetime(2026, 12, 28, 14, 3), "14:07"
        again = self.run_live()
        self.assertIn("0 alerts.", again)
        self.assertIn("14:07  Mon 14:07 Leicester is off", again)
        self.assertEqual(list(self.kept()["races"]), ["r1"])

    def test_the_limit_for_a_day(self):
        self.board = lambda clock: {"Calico": 3 + int(clock[3:]) / 100}  # it changes at every look
        self.write("Calico at 9.0 or better")
        printed = self.run_live("--max-tokens", "3", DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
        self.assertIn("It looks every 150 seconds", printed)  # two tokens are left for five minutes
        self.assertEqual(self.kept()["spent"], {"2026-12-28": 3})
        self.now, self.asked = datetime(2026, 12, 28, 14, 0), []
        again = self.run_live("--max-tokens", "3", DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
        self.assertIn("Your limit is 3 tokens a day. 3 are spent, and the next look costs 1.", again)
        self.assertEqual(self.reads(), [])
        self.now, self.cost = datetime(2026, 12, 29, 14, 0), 1001  # a new day, and the limit that is on by default
        self.assertIn("Your limit is 1000 tokens a day. 0 are spent, and the next look costs 1001.", self.run_live())
        self.assertEqual(self.reads(), [])

    def test_a_watch_past_midnight(self):
        self.board = lambda clock: {"Calico": 3 + int(clock[:2] + clock[3:]) / 10000}  # it changes at every look
        self.write("Calico at 9.0 or better")
        for spent, most, *options in [(0, 199, "--max-tokens", "100"), (98, 101, "--max-tokens", "100"), (0, 14, "--every", "5000")]:
            (self.folder / "memory.json").write_text(json.dumps({"spent": {"2026-12-27": spent}, "races": {}}))
            self.now, self.asked = datetime(2026, 12, 27, 20, 0), []
            self.assertIn(f"for {most} tokens at most", self.run_live(*options))
            looks = [clock for clock, *_ in self.reads()][1:]  # the first read finds the horses. Its price is said before
            self.assertLessEqual(len(looks), most, options)
            self.assertLess(min(looks), "01:24", options)  # a new day has new tokens, and it doesn't sleep through them

    def test_a_look_that_does_not_divide_the_limit_never_stops_it_before_midnight(self):
        self.board = lambda clock: {"Calico": 3 + int(clock[:2] + clock[3:]) / 10000}
        self.write("Calico at 9.0 or better")
        self.now, self.cost = datetime(2026, 12, 27, 12, 0), 2  # as a look at eight races does
        printed = self.run_live("--max-tokens", "101")
        self.assertNotIn("Your limit is 101 tokens a day.", printed)
        self.assertIn("14:05  Mon 14:05 Leicester is off", printed)

    def test_a_race_that_nobody_prices_any_more(self):
        for last, said in [("14:04", []), ("14:02", ["14:03"])]:  # prices often go in the last minute, and that is no news
            self.board = lambda clock: {"Calico": 3.0, "Red Rum": 4.0} if clock < last else {}
            self.now = datetime(2026, 12, 28, 14, 0)
            self.assertEqual(re.findall("(.{5})  Mon 14:05 Leicester: no bookmaker here has a price", self.run_live()), said)

    def test_the_phone_hears_when_the_prices_stay_away(self):
        self.write("Calico at 9.0 or better")
        self.offs["r1"], self.trouble = "14:20", {f"14:{minute:02}": 503 for minute in (1, 2, 3, *range(6, 20))}
        self.run_live(DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
        self.assertEqual([clock for clock, *_ in self.posts], ["14:10"])  # not for three looks, and once for the rest

    def test_trouble_in_plain_words(self):
        for status, words in [(401, "The API doesn't know this key. Copy all of it again from https://app.oddsrelay.io"),
                              (402, "You don't have the tokens for this. It costs 5, and you have 2."),
                              (403, "The API said no. In the API's words. (HTTP 403, request r)")]:
            self.now, self.trouble, self.posts = datetime(2026, 12, 28, 14, 0), {"14:01": status}, []
            printed = self.run_live(DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
            self.assertIn(words, printed)
            self.assertIn(f"Your price alerts have stopped. {words}", self.posts[-1][2]["content"])  # and so does the phone
        for status, words in [(429, "That was too many calls at once."), (503, "The API can't give prices just now."),
                              ("down", "The API could not be reached.")]:
            self.now, self.trouble = datetime(2026, 12, 28, 14, 0), {"14:01": status, "14:02": status}
            (self.folder / "memory.json").unlink()
            printed = self.run_live()
            self.assertEqual(printed.count(words), 1, printed)  # said once, and it goes on
            self.assertIn("14:03  Calico, Mon 14:05 Leicester: 3.50", printed)

    def test_a_damaged_reply(self):
        self.damaged = "14:01"
        printed = self.run_live()
        self.assertIn("14:01  The API can't give prices just now. It tries again every 60 seconds.", printed)
        self.assertIn("14:02  Calico, Mon 14:05 Leicester: 3.50", printed)

    def test_discord_and_telegram(self):
        words = "Calico, Mon 14:05 Leicester: 3.50 at Bet365, Betfred, Coral and 1 more. Your line: Calico at 3.5 or better"
        self.run_live(DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
        self.assertEqual(self.posts, [("14:02", SECRETS["DISCORD_WEBHOOK_URL"], {"content": words, "allowed_mentions": {"parse": []}},
                                       "DiscordBot (https://oddsrelay.io, 1)")])
        self.now, self.posts = datetime(2026, 12, 28, 14, 0), []
        (self.folder / "memory.json").unlink()
        self.run_live(TELEGRAM_BOT_TOKEN="77:BoT", TELEGRAM_CHAT_ID="-100555")
        self.assertEqual([post[1:3] for post in self.posts],
                         [("https://api.telegram.org/bot77:BoT/sendMessage", {"chat_id": "-100555", "text": words})])
        self.assertIn("Sent to Discord.", run("--test", env=SECRETS))
        self.assertIn("There is nowhere to send it", run("--test"))

    def test_an_alert_that_could_not_be_sent_is_tried_again(self):
        self.post_status = 404
        real = self.sleep
        def mended(seconds):
            real(seconds)
            self.post_status = 200 if self.now.minute >= 4 else 404
        with mock.patch("price_alerts.time.sleep", mended):
            printed = self.run_live(DISCORD_WEBHOOK_URL=SECRETS["DISCORD_WEBHOOK_URL"])
        self.assertEqual([clock for clock, *_ in self.posts], ["14:02", "14:03", "14:04"])
        self.assertIn("14:02  Discord refused the message (HTTP 404). The next look tries again: Calico", printed)
        self.assertIn("1 alert.", printed)

    def test_no_secret_is_printed_or_kept(self):
        self.post_status, printed = 500, []
        telegram = {name: SECRETS[name] for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")}
        for env in [{"DISCORD_WEBHOOK_URL": SECRETS["DISCORD_WEBHOOK_URL"]}, telegram, {"DISCORD_WEBHOOK_URL": "discord.test/HoOk"}]:
            for trouble in [{}, {"14:02": 401}, {"14:01": "down"}, {"14:00": 402}]:
                self.now, self.trouble = datetime(2026, 12, 28, 14, 0), trouble
                printed.append(self.run_live(**env))
                printed.append(run("--test", env=env))
                printed.append("".join(path.read_text() for path in self.folder.iterdir()))
        for secret in ["SeCrEt", "HoOk", "BoT", "100555", "discord.test"]:
            self.assertNotIn(secret, "".join(printed))
        self.assertIn("That isn't a whole key", self.run_live(ODDSRELAY_KEY="or_live_\u2022\u2022\u2022SeCr"))

    def test_races_abroad_are_left_out(self):
        self.offs["r2"] = "14:06"  # reply() puts this one abroad
        self.write("Calico Two at 3.0 or better")
        for self.abroad in "Newcastle (AUS)", "Stoney Creek":  # not every one has its country after it
            self.now = datetime(2026, 12, 28, 14, 0)
            self.assertIn("No race to come here has 'Calico Two'. Did you mean Calico?", self.run_live(), self.abroad)


class SmallThings(unittest.TestCase):
    def test_summer_time(self):
        for utc, uk in [("2026-07-01T14:30:00Z", "2026-07-01 15:30"), ("2026-12-28T14:30:00Z", "2026-12-28 14:30"),
                        ("2027-03-28T00:59:00Z", "2027-03-28 00:59"), ("2027-03-28T01:00:00Z", "2027-03-28 02:00"),
                        ("2026-10-25T01:00:00Z", "2026-10-25 01:00")]:
            self.assertEqual(program.uk_time(utc), uk)

    def test_the_public_words(self):
        text = README + Path(program.__file__).read_text(encoding="utf-8")
        for word in ["\u2014", "\u2013", "e.g.", "i.e.", "etc."]:
            self.assertNotIn(word, text)
        for link in re.findall(r"https://(?:app\.)?oddsrelay\.io[^\s)\"']*", README):
            if "utm_" not in link:
                self.assertIn(link, ["https://oddsrelay.io", "https://app.oddsrelay.io/signup"])  # as the program prints them


if __name__ == "__main__":
    unittest.main()
