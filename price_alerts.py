"""Price alerts for British and Irish horse racing. Write down what you want to hear about, and this tells you once.

    python3 price_alerts.py           the recorded day, or live prices when your key is in ODDSRELAY_KEY
    python3 price_alerts.py --live    live prices. It asks for your key if it can't find it
    python3 price_alerts.py --help    the other options

What you want to hear about goes in alerts.txt, one line for each thing:

    Sans Bruit at 3.5 or better
    Clonbury Court falls by 15 per cent
    14:25 Cheltenham falls by 15 per cent

It needs Python 3.9 or later, and nothing else.
"""
import argparse
import csv
import getpass
import gzip
import json
import math
import os
import re
import ssl
import sys
import time
import unicodedata
import zlib
from collections import Counter, namedtuple
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from difflib import get_close_matches
from functools import partial
from http.client import HTTPException
from pathlib import Path
from statistics import median
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
DAY = HERE / "data" / "price-changes-2026-12-12.csv.gz"
MEMORY = HERE / "memory.json"  # first prices, what you have been told and the day's tokens. No key or address is in it
API = "https://api.oddsrelay.io"
# The bookmakers it asks for, 40 at most. It finds your horses at the first three, and then watches them at all of these
BOOKMAKERS = """bet365 sky_bet paddy_power betfred william_hill ladbrokes coral boylesports unibet betvictor betway
    888sport 10bet virgin_bet spreadex quinnbet star_sports betmgm hollywoodbets grosvenor""".split()
FAR = 1.25  # one bookmaker's price this many times the next one's may be a mistake, so it sets nothing off
ROUNDED = 0.01  # 11/8 is 2.375 at one bookmaker, 2.38 at another and 2.37 at a third
TRUST = ssl.create_default_context()
if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").exists():  # Python from python.org can come without any
    TRUST.load_verify_locations("/etc/ssl/cert.pem")
say = partial(print, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--live", action="store_true", help="live prices. It asks for your key if it can't find it")
    which.add_argument("--recording", action="store_true", help="the recorded day, even when you have a key")
    which.add_argument("--test", action="store_true", help="send one message to your Discord or Telegram, and stop")
    parser.add_argument("--bookmakers", metavar="A,B", default="",
                        help="only tell me of 'or better' at these, such as 'bet365, sky bet' (all of them)")
    parser.add_argument("--every", metavar="N", type=int, default=60, help="seconds between two live looks (60)")
    parser.add_argument("--max-tokens", metavar="N", type=int, default=1000, help="the most to spend in a day (1000)")
    args, other = parser.parse_known_args(argv)
    if other:  # it may be a key, so it isn't printed
        parser.error("those are all the options. If you typed your key, leave it out: --live asks for it")
    if hasattr(sys.stdout, "reconfigure"):  # a window that has no such letter prints ? for it
        sys.stdout.reconfigure(errors="replace")
    if args.test:
        where = send("This is a test. Your price alerts will arrive here.")
        return say(f"Sent to {where}." if where else "There is nowhere to send it. Set DISCORD_WEBHOOK_URL, or both "
                   "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
    lines, live = read_lines(HERE / "alerts.txt"), args.live or os.environ.get("ODDSRELAY_KEY") and not args.recording
    if live:
        key, memory = find_key(), recall()
        say("Live prices, read with your key for your own use.")
        names = {b["key"]: b["name"] for b in get("/v2/bookmakers", key, region="uk")[0]["data"]
                 if not b["is_exchange"] and not b["key"].startswith("betfair")}
        mine = choose(args.bookmakers, names)
        if lost := [k for k in BOOKMAKERS if k not in names]:  # mistyped, or away for now
            say(f"Not on the API's UK list just now, so left out: {', '.join(lost)}.")
        names = {k: names[k] for k in [*mine, *(k for k in BOOKMAKERS if k in names and k not in mine)][:40]}
        races = search(key, names, memory, args.max_tokens)
    else:
        memory = {"races": {}}
        say("Recording, not live: Saturday 12 December 2026, a look every ten minutes from 07:00 to 18:00.\n"
            "Prices by OddsRelay (https://oddsrelay.io), CC BY 4.0.")
        races = next(recorded())[1]
        mine = choose(args.bookmakers, {name: name for race in races for name in race["prices"]})
    watch = point(lines, races)
    say("\nWatching, from alerts.txt:")
    for race, about in watch.values():
        for line, horse in about:
            say(f"  {line.text}  ->  {race['horses'][horse] if horse else 'Every horse'}, {race['name']}")
    say()
    looks = watching(key, [race for race, _ in watch.values()], names, memory, args) if live else recorded()
    try:
        told = follow(looks, watch, memory, set(mine.values()), live)
    except SystemExit as stop:  # silence would read as 'nothing has happened', so your phone hears of it too
        with suppress(Later):
            send(f"Your price alerts have stopped. {stop}")
        raise
    say(f"\n{told} alert{'s' * (told != 1)}. Data, not advice: a price can move before you get to it. 18+")
    if not live:
        say("For live prices, add --live. It asks for a key, from https://app.oddsrelay.io/signup")


def follow(looks, watch, memory, mine, live):
    """Go through the looks and say each alert once. A race is left alone from its off. Returns how many there were."""
    told = 0
    for now, races in looks:
        here = {race["id"]: race for race in races}
        for id, (before, about) in watch.items():
            race = here.get(id, {**before, "prices": {}})  # one that the API has dropped has no prices
            watch[id] = race, about  # one that is put back has a new off
            if race["off"] <= now:
                continue
            seen = memory["races"].setdefault(id, {"first": {}, "horses": {}, "missing": [], "told": []})
            seen.update(off=race["off"], horses={**before["horses"], **seen["horses"]})
            for key, words in alerts(race, about, seen, mine).items():
                try:
                    if live:
                        send(words)
                except Later as trouble:  # it isn't marked as told, so the next look finds it again
                    say(f"{now[11:]}  {trouble} The next look tries again: {words}")
                    break
                seen["told"].append(key)
                told += 1
                say(f"{now[11:]}  {words}")
                if live:
                    save(memory)
        for id in [id for id, (race, _) in watch.items() if race["off"] <= now]:
            say(f"{now[11:]}  {watch.pop(id)[0]['name']} is off, so there is no more about it.")
        if live:
            save(memory)
    return told


# ---- what sets off an alert -----------------------------------------------------------------------------------------

def alerts(race, about, seen, mine=()):
    """What one look at a race sets off and you haven't been told, as {what to remember it by: the words}.

    race    {"id", "name", "off", "course", "horses": {horse id: name}, "prices": {bookmaker: {horse id: price}}}
    about   [(line, horse id)], the lines about this race. With no horse id, a line is about every horse in it
    seen    {"first": {bookmaker: {horse id: its first price there}}, "horses", "missing": the horses that were
            missing at the last look, "told": what you have been told}. This look is added to it
    """
    prices, first, found = race["prices"], seen["first"], {}
    if not prices:  # nobody prices the race. As for a horse, it is said when two looks in a row agree
        twice, seen["missing"] = seen["missing"] == ["race"], ["race"]
        words = f"{race['name']}: no bookmaker here has a price for it any more. It may have been called off."
        return {"no prices": words} if twice and "no prices" not in seen["told"] else {}
    seen["horses"].update(race["horses"])
    for who, book in prices.items():  # a first price stays, so one that is missing from a look is no move
        first[who] = {**book, **first.get(who, {})}
    now = {horse: {who: book[horse] for who, book in prices.items() if horse in book} for horse in seen["horses"]}
    # A horse that half of the bookmakers or fewer still price has most likely come out of the race
    gone = [horse for horse in now if len(prices) > 3 and 2 * len(now[horse]) <= len(prices)]
    for line, named in about:
        for horse in [named] if named else now:
            where, left = f"{seen['horses'][horse]}, {race['name']}", len(now[horse])
            if horse in gone:
                # It is said when two looks in a row agree. A spelling that only one bookmaker uses was never a runner
                ran = named or 2 * sum(horse in book for book in first.values()) > len(first)
                if ran and horse in seen["missing"]:
                    found[f"out {horse}"] = (f"{where}: it has most likely come out of the race. {left or 'None'} of "
                                             f"the {len(prices)} bookmakers here still price{'s' * (left < 2)} it.")
            elif line.price:
                price, at = longest(now[horse], mine)
                if price >= line.price - ROUNDED:
                    at = ", ".join(at[:3]) + f" and {len(at) - 3} more" * (len(at) > 3)
                    found[f"{line.text} {horse}"] = f"{where}: {price:.2f} at {at}. Your line: {line.text}"
            else:
                cut, was, price, others = fall(horse, prices, first)
                if round(cut, 6) >= line.fall:
                    but = " What came off when another horse came out isn't counted." * (others >= 0.005)
                    found[f"{line.text} {horse}"] = (f"{where}: down {cut:.0f}%, from {was:.2f} to {price:.2f}, "
                                                     f"the middle price of {left} bookmakers.{but}")
    seen["missing"] = gone
    return {key: words for key, words in found.items() if key not in seen["told"]}


def longest(offers, mine=()):
    """The longest price on a horse and who has it, leaving out one bookmaker's that is far above all the others."""
    offers = sorted(((price, who) for who, price in offers.items()), reverse=True)
    if len(offers) < 2:  # nobody to judge it by
        return 0, []
    if offers[0][0] >= FAR * offers[1][0]:
        del offers[0]
    offers = [(price, who) for price, who in offers if not mine or who in mine]
    best = max(offers)[0] if offers else 0
    return best, sorted(who for price, who in offers if price == best)


def fall(horse, prices, first):
    """How far a horse has been cut in per cent, from what, to what, and the share of the prices that has come out.

    It is the middle first price against the middle price now, at the same bookmakers. When a horse comes out, every
    price left is cut to match. That part isn't counted. At least half of the bookmakers must have cut, and two of them.
    """
    books = [(book[horse], prices[who][horse],  # and what this bookmaker had on the horses that it has taken out since
              sum(1 / book[other] for other in book.keys() - prices[who].keys()) / sum(1 / p for p in book.values()))
             for who, book in first.items() if horse in book and horse in prices.get(who, {})]
    cuts = sum(price < 0.999 * was * (1 - out) for was, price, out in books)
    if cuts < 2 or 2 * cuts < len(books):
        return 0, 0, 0, 0
    was, price, out = (median(column) for column in zip(*books))
    return 100 * (1 - price / (was * (1 - out))), was, price, out


# ---- your lines -----------------------------------------------------------------------------------------------------

SMALL = "the|in|at|race"  # words that say nothing about which horse it is
Line = namedtuple("Line", "text who price fall")  # one of price and fall has a number, and the other is 0
WRITTEN = re.compile(r"""
    (?:tell\s+me\s+(?:when|if|about)\s+)?  (?P<who>.+?)  \s*[,:]?  (?:\s+(?:(?:is\s+)?at|is|(?:when|if)\s+it))?  \s+
    (?: (?P<price>\d+(?:\.\d+)?) (?:/(?P<under>[1-9]\d*))? \s* (?:or\s+(?:better|more|longer|bigger|higher)|\+)
      | (?:falls?|drops?|shortens?) \s+ (?:by\s+)? (?P<fall>\d+(?:\.\d+)?) \s* (?:%|per\s?cent) ) \.?""", re.I | re.X)


def read_lines(path):
    lines = []
    for at, text in enumerate(path.read_text("utf-8-sig", "replace").splitlines() if path.exists() else [], 1):
        text = " ".join(text.split("#")[0].split())  # what comes after a # is a note
        if text:
            found = WRITTEN.fullmatch(text)
            numbers = found.group("price", "under", "fall") if found else (0, 0, 0)
            price, under, cut = (float(number or 0) for number in numbers)
            price = price / under + 1 if under else price  # 3/1 is 4.0
            if not (price > 1 or 0 < cut < 100):
                sys.exit(f"Line {at} of alerts.txt can't be read. Write it like one of these:\n\n"
                         "  Sans Bruit at 3.5 or better\n  14:25 Cheltenham falls by 15 per cent")
            lines.append(Line(text, found["who"], price, cut))
    return lines or sys.exit("There is nothing in alerts.txt yet. Write a line such as: Sans Bruit at 3.5 or better")


def point(lines, races):
    """What the lines are about: {race id: (race, [(line, horse id)])}. When two fit it asks, and never guesses."""
    watch = {}
    for line in lines:
        fits = find(line.who, races)
        if len(fits) > 1:
            shown = "".join(f"  {race['horses'][horse] + ', ' if horse else ''}{day(race['off'])} {race['off'][11:]} "
                            f"{race['course']}\n" for race, horse in fits[:20])
            sys.exit(f"'{line.text}' fits {len(fits)}:\n\n{shown}\nWhich one do you mean? In alerts.txt, write the "
                     "horse's whole name, or add the time or the day of the race. Then run this again.")
        if not fits:
            names = {horse: name for race in races for horse, name in race["horses"].items()}
            near = " or ".join(names[horse] for horse in get_close_matches(same(line.who), names))
            say(f"\nNo race to come here has '{line.who}'." + f" Did you mean {near}?" * bool(near))
        for race, horse in fits:
            watch.setdefault(race["id"], (race, []))[1].append((line, horse))
    return watch or sys.exit("So there is nothing to watch. Change alerts.txt, and run this again.")


def find(who, races):
    """The horses that fit what you wrote, as [(race, horse id)]. For a whole race there is no horse id."""
    exact, whole, part = [], [], []
    for race in races:
        # This race's own time (14:25 or 2.25), its day and its course are taken out, and what is left is the horse
        (hour, minute), today, course = race["off"][11:].split(":"), day(race["off"]), race["course"]
        own = "|".join([rf"0?(?:{int(hour)}|{(int(hour) - 1) % 12 + 1})[:.]{minute}", rf"{today[:3]}(?:{today[3:]})?",
                        re.escape(course), re.escape(re.split("[ -]", course)[0]), SMALL])
        left = same(re.sub(rf"\b(?:{own})\b", " ", who, flags=re.I))
        for horse, name in race["horses"].items():
            if horse == same(who) or left and left == same(re.sub(rf"\b(?:{SMALL})\b", " ", name, flags=re.I)):
                exact.append((race, horse))
            elif len(left) > 3 and left in horse:
                part.append((race, horse))
        whole += [(race, None)] * (not left)
    return exact or whole or part


def same(name):
    """One form for a horse's spellings: "We're Red And Blue", "WERE RED & BLUE", "Were Red And Blue (IRE)"."""
    return re.sub(r"\(.*?\)|#.*|[^a-z0-9]", "", unicodedata.normalize("NFKD", name.replace("&", "and")).lower())


def day(off):
    return f"{datetime.fromisoformat(off):%A}"


def choose(asked, names):
    """The bookmakers you asked for, as {key: name}."""
    asked = {same(name) for name in asked.split(",")} - {""}
    mine = {key: name for key, name in names.items() if same(name) in asked}
    if len(mine) < len(asked):
        sys.exit(f"One of those bookmakers isn't here. These are: {', '.join(sorted(names.values(), key=str.lower))}")
    return mine


# ---- the recorded day -----------------------------------------------------------------------------------------------

def recorded():
    """Each look at the recorded day: the time, and the races still to run."""
    changes, races = {}, {}
    with gzip.open(DAY, "rt", encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            changes.setdefault(row["time"], []).append(row)
    for now in sorted(changes):
        for row in changes[now]:  # a price stands until its next row, and a blank one means that there is none
            name, horse = f"{row['off']} {row['course']}", same(row["horse"])
            race = races.setdefault(name, {"id": name, "name": name, "off": f"2026-12-12 {row['off']}",
                                           "course": row["course"], "horses": {}, "prices": {}})
            race["horses"][horse] = row["horse"]
            race["prices"].setdefault(row["bookmaker"], {})[horse] = float(row["price"] or 0)
        yield f"2026-12-12 {now}", [
            {**race, "prices": {who: {horse: price for horse, price in book.items() if price}
                                for who, book in race["prices"].items() if any(book.values())}}
            for race in races.values() if race["off"][11:] > now]


# ---- live prices ----------------------------------------------------------------------------------------------------

class Later(Exception):
    """Something that may work in a while: no answer, or too many calls at once."""


# The API's races don't say which country they are in, so these are the courses of Britain, then the courses of Ireland
COURSES = re.compile(
    "(The )?(Aintree|Ascot|Ayr|Bangor|Bath|Beverley|Brighton|Carlisle|Cartmel|Catterick|Chelmsford|Cheltenham|Chepstow|"
    "Chester|Doncaster|Epsom|Exeter|Fakenham|Ffos Las|Fontwell|Goodwood|Great Yarmouth|Hamilton|Haydock|Hereford|"
    "Hexham|Huntingdon|Kelso|Kempton|Leicester|Lingfield|Ludlow|Market Rasen|Musselburgh|Newbury|Newcastle|Newmarket|"
    "Newton Abbot|Nottingham|Perth|Plumpton|Pontefract|Redcar|Ripon|Salisbury|Sandown|Sedgefield|Southwell|Stratford|"
    "Taunton|Thirsk|Uttoxeter|Warwick|Wetherby|Wincanton|Windsor|Wolverhampton|Worcester|Yarmouth|York|"
    "Ballinrobe|Bellewstown|Clonmel|Cork|Curragh|Down Royal|Downpatrick|Dundalk|Fairyhouse|Galway|Gowran|Kilbeggan|"
    "Killarney|Laytown|Leopardstown|Limerick|Listowel|Naas|Navan|Punchestown|Roscommon|Sligo|Thurles|Tipperary|"
    "Tramore|Wexford)\\b(?! Au\\b)", re.I)


def search(key, names, memory, most):
    """Every British and Irish race to come that has prices, with its horses. One cheap call for the whole sport."""
    # Always the first three of the list above, because the ones you name may open a race later than they do
    ask, page, events = call([*dict.fromkeys(k for k in [*BOOKMAKERS, *names] if k in names)][:3]), {}, []
    say(f"Tokens to find your horses: {quote(key, ask)}.")
    while page is not None:
        found, headers, _ = buy(key, {**ask, **page}, memory, most)
        events += found
        page = {"cursor": headers["X-Next-Cursor"]} if headers.get("X-Next-Cursor") else None
    # An event with a name of its own is a market open weeks before its race
    return shape([event for event in events if COURSES.match(event.get("venue") or "") and "(" not in event["venue"]
                  and not event.get("event_name")], names, memory["races"])


def watching(key, races, names, memory, args):
    """Each live look: the time, and the races you watch. It ends when the last of them is off."""
    offs, asked, etag, missed = {race["id"]: race["off"] for race in races}, None, "", 0
    cost = quote(key, call(names, eventIds=",".join(offs)))
    while True:
        now, last = clock(), max(offs.values())
        ids = [id for id, off in offs.items() if off > now]
        if not ids:
            yield now, []
            return
        # As often as you asked, or less often when the day's tokens wouldn't last until midnight or the last race's off
        at, end = datetime.fromisoformat(now), datetime.fromisoformat(last)
        left, night = (end - at).total_seconds(), 86400 - 3600 * at.hour - 60 * at.minute
        spare = max(args.max_tokens - memory["spent"].get(now[:10], 0), cost, 1)
        # In whole looks: a token that can't pay for one would stop it for good just before midnight
        wait = min(max(args.every, 1, min(left, night) / (spare // max(cost, 1))), left)
        if asked is None:
            days = (end.date() - at.date()).days  # each of them has tokens of its own
            most = min(cost * math.ceil(left / max(args.every, 1)), spare + days * args.max_tokens)
            say(f"Tokens for one look: {cost}, or none when no price has changed. It looks every {wait:.0f} seconds"
                f"{' at first' * (days > 0)}\nuntil {last[11:]} on {day(last)}, for {most} tokens at most. Your limit "
                f"is {args.max_tokens} a day.\n\nNow it says nothing until there is news. Ctrl+C stops it.\n")
        ask = call(names, eventIds=",".join(ids))
        try:
            reply, headers, cost = buy(key, ask, memory, args.max_tokens, etag if ask == asked else "")
            if reply is not None:
                races, etag = shape(reply, names, offs), headers.get("ETag") or ""
                offs.update({race["id"]: race["off"] for race in races})
            asked, missed = ask, 0
            yield now, races
        except Later as later:
            asked, missed = asked or {}, missed + 1
            wait = max(wait, 60)  # the longest that the API asks anybody to wait
            words = f"{later} It tries again every {wait:.0f} seconds."
            if missed == 1:  # it is said once on your screen, and once on your phone if it lasts
                say(f"{now[11:]}  {words}")
            if missed == 5:
                with suppress(Later):
                    send(f"Your price alerts can't see the prices. {words}")
        time.sleep(wait)


def call(names, **more):
    """The cheapest call for the prices: nothing but the winner, at these bookmakers."""
    return {"region": "uk", "sports": "horse_racing", "markets": "outright_winner", "bookmakers": ",".join(names),
            "format": "bare", **more}


def quote(key, ask):
    """What a call would cost. Asking is free."""
    return get("/v2/odds/raw", key, **ask, quote="true")[0]["cost"]


def buy(key, ask, memory, most, etag=""):
    """The reply to a call, its headers and its price. It stops when that would pass the day's limit."""
    today, cost = clock()[:10], quote(key, ask)
    spent = memory["spent"].get(today, 0)
    if spent + cost > most:
        sys.exit(f"Your limit is {most} tokens a day. {spent} are spent, and the next look costs {cost}. Run it again "
                 "tomorrow, or raise the limit with --max-tokens.")
    memory["spent"] = {today: spent + cost}  # counted first, because a call that gets no answer may still be charged
    save(memory)
    reply, headers = get("/v2/odds/raw", key, etag, **ask)
    memory["spent"] = {today: spent + int(headers.get("X-Tokens-Cost") or cost)}
    return reply, headers, cost


def shape(events, names, known):
    """The API's events as alerts() takes them. When two events became one, the race keeps the id we know it by."""
    races = []
    for event in events:
        spelt, prices, off = {}, {}, uk_time(event["commence_time"])
        for bookmaker in event["bookmakers"]:
            for outcome in (o for market in bookmaker["markets"] for o in market["outcomes"]):
                if bookmaker["key"] in names and (outcome.get("price") or 0) > 1:
                    spelt.setdefault(same(outcome["name"]), Counter())[outcome["name"]] += 1
                    prices.setdefault(names[bookmaker["key"]], {})[same(outcome["name"])] = outcome["price"]
        ids = [event["id"], *(event.get("previous_ids") or [])]
        races.append({"id": next((id for id in ids if id in known), ids[0]), "off": off, "course": event["venue"],
                      "name": f"{day(off)[:3]} {off[11:]} {event['venue']}", "prices": prices,
                      "horses": {horse: spellings.most_common(1)[0][0] for horse, spellings in spelt.items()}})
    return races


def find_key():
    key = os.environ.get("ODDSRELAY_KEY", "").strip()
    with suppress(EOFError):  # nobody is there to paste it, as when a timer runs this
        key = key or getpass.getpass("Paste your OddsRelay key and press Enter. It is hidden and isn't saved: ").strip()
    if not re.fullmatch("[!-~]+", key):  # nothing, or a key with its middle shown as dots
        sys.exit("That isn't a whole key. Copy it from https://app.oddsrelay.io. New: https://app.oddsrelay.io/signup")
    return key


def get(path, key, etag="", **query):
    """One call to the API: the reply and its headers. The reply is None when nothing has changed since the etag."""
    request = Request(f"{API}{path}?{urlencode(query)}", headers={
        "Authorization": f"Bearer {key}", "Accept-Encoding": "gzip", "User-Agent": "odds-price-alerts",
        **({"If-None-Match": etag} if etag else {})})
    try:
        try:
            reply = urlopen(request, timeout=30, context=TRUST)
        except HTTPError as error:  # it can be read as a reply can
            reply = error
        with reply:
            status, headers, body = reply.status, reply.headers, reply.read()
    except (OSError, HTTPException):
        raise Later("The API could not be reached.") from None
    if status == 304:
        return None, headers
    try:
        body = json.loads(gzip.decompress(body) if headers.get("Content-Encoding") == "gzip" else body)
    except (OSError, EOFError, ValueError, zlib.error):  # cut short, or not from the API at all
        body = None
    if status == 200 and body is not None:
        return body, headers
    error = body["error"] if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
    if status == 429:
        raise Later("That was too many calls at once.")
    if status == 200 or status >= 500:
        raise Later("The API can't give prices just now.")
    if status == 401:
        sys.exit("The API doesn't know this key. Copy all of it again from https://app.oddsrelay.io")
    if status == 402:
        sys.exit(f"You don't have the tokens for this. It costs {error.get('cost', 'more')}, and you have "
                 f"{error.get('remaining', 'fewer')}. Your plan is at https://app.oddsrelay.io/billing")
    sys.exit(f"The API said no. {error.get('message', 'It did not say why.')} "
             f"(HTTP {status}, request {error.get('request_id', 'unknown')})")


def uk_time(stamp):
    """'2026-07-01T14:30:00Z' on a clock in Britain: '2026-07-01 15:30'. Summer time ends on October's last Sunday."""
    when = datetime.strptime(stamp[:16], "%Y-%m-%dT%H:%M")
    ends = [datetime(when.year, month, 31, 1) for month in (3, 10)]
    first, last = (end - timedelta(days=(end.weekday() + 1) % 7) for end in ends)
    return f"{when + timedelta(hours=first <= when < last):%Y-%m-%d %H:%M}"


def clock():
    return uk_time(datetime.now(timezone.utc).isoformat())


# ---- telling you, and remembering that it did -----------------------------------------------------------------------

def send(text):
    """Post to your Discord or your Telegram if you have set one, and say which. An error never has the address in it,
    because whoever has that can post as you."""
    hook, bot, chat = (os.environ.get(name, "").strip()
                       for name in ("DISCORD_WEBHOOK_URL", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"))
    if hook:
        where, url, body = "Discord", hook, {"content": text, "allowed_mentions": {"parse": []}}
    elif bot and chat:
        where, url, body = "Telegram", f"https://api.telegram.org/bot{bot}/sendMessage", {"chat_id": chat, "text": text}
    else:
        return ""
    try:  # Discord turns away a program that doesn't name itself in this way
        urlopen(Request(url, json.dumps(body).encode(), {
            "Content-Type": "application/json", "User-Agent": "DiscordBot (https://oddsrelay.io, 1)"}),
            timeout=30, context=TRUST).close()
    except HTTPError as error:
        raise Later(f"{where} refused the message (HTTP {error.code}).") from None
    except (OSError, ValueError, HTTPException):
        raise Later(f"{where} could not be reached. Is its address or token whole?") from None
    return where


def recall():
    """What was kept, without the races that were off before today."""
    try:
        kept = json.loads(MEMORY.read_text(encoding="utf-8"))
        return {"spent": kept["spent"], "races": {id: r for id, r in kept["races"].items() if r["off"] >= clock()[:10]}}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # there is none yet, or it can't be read
        return {"spent": {}, "races": {}}


def save(memory):
    """Write all of the file or none of it, so that a stop half way leaves the old one."""
    part = MEMORY.with_suffix(".part")
    part.write_text(json.dumps(memory), encoding="utf-8")
    os.replace(part, MEMORY)


if __name__ == "__main__":
    try:
        main()
    except Later as trouble:
        sys.exit(str(trouble))
    except OSError as error:
        sys.exit(f"{error.filename or 'A file'} can't be opened or written to. {error.strerror}.")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run it again and it carries on, without repeating an alert.")
