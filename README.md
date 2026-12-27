# Price alerts for UK and Irish horse racing

Write down a horse and the price you want, and this tells you once when a bookmaker has it: on your screen, on Discord
or on Telegram. It can also tell you when a price falls. One recorded Saturday comes with it, so you can see it work now
with no key and no sign-up.

It is one Python file, made by [OddsRelay][home], which sells an API for bookmakers' prices ([docs][docs],
[plans][pricing]). With a key for that, it watches the races to come in Britain and Ireland.

## See it work

With [Python](https://www.python.org/downloads/) 3.9 or later and nothing else to install:

```sh
git clone https://github.com/oddsrelay/odds-price-alerts
cd odds-price-alerts
```

Without Git, press Code and then Download ZIP, and unpack it. Open a terminal (Terminal on a Mac, PowerShell on
Windows), type `cd` and a space, drag in the folder that has `price_alerts.py` in it, and press Enter. On Windows, type
`py` where this says `python3`.

```sh
python3 price_alerts.py
```

```
Recording, not live: Saturday 12 December 2026, a look every ten minutes from 07:00 to 18:00.
Prices by OddsRelay (https://oddsrelay.io), CC BY 4.0.

Watching, from alerts.txt:
  Sans Bruit at 3.5 or better  ->  Sans Bruit, 14:25 Cheltenham
  14:25 Cheltenham falls by 15%  ->  Every horse, 14:25 Cheltenham
  Clonbury Court falls by 15 per cent  ->  Clonbury Court, 14:47 Fairyhouse

08:40  Clonbury Court, 14:47 Fairyhouse: down 23%, from 13.00 to 10.00, the middle price of 18 bookmakers.
10:00  Matterhorn, 14:25 Cheltenham: down 20%, from 15.00 to 12.00, the middle price of 18 bookmakers.
10:10  Sans Bruit, 14:25 Cheltenham: 3.75 at Betway, Coral, Ladbrokes. Your line: Sans Bruit at 3.5 or better
11:00  Calico, 14:25 Cheltenham: down 20%, from 5.00 to 4.00, the middle price of 18 bookmakers.
14:30  14:25 Cheltenham is off, so there is no more about it.
14:50  14:47 Fairyhouse is off, so there is no more about it.

4 alerts. Data, not advice: a price can move before you get to it. 18+
For live prices, add --live. It asks for a key, from https://app.oddsrelay.io/signup
```

## Write your own lines

They go in `alerts.txt`, in the same folder. Open it in Notepad or TextEdit and put your own lines in place of the three
there, one for each thing you want to hear about:

| A line | When it tells you |
|---|---|
| `Sans Bruit at 3.5 or better` | A bookmaker has 3.50 or longer. `5/2 or better` is the same |
| `Clonbury Court falls by 15 per cent` | The middle of the bookmakers' prices is 15% below the first one it saw |
| `14:25 Cheltenham falls by 15 per cent` | The same, for each horse in that race |

Without `--live` it plays the recorded Saturday, so it only knows that day's horses.

Capitals, apostrophes and `(IRE)` make no difference, and part of a name will do. If two horses fit, it lists them and
asks which one you mean. You can add the day, the time or the course to a line to say which.

- It tells you once. `memory.json` remembers that, so a restart doesn't repeat it.
- One bookmaker's price that is 25% or more above all the others is left out, in case it is a mistake. So is a price
  that only one bookmaker has. If two bookmakers make the same mistake, it still tells you.
- A fall counts when at least half of the bookmakers have cut the horse. When a horse comes out, the others are cut to
  match, and that part isn't counted. At long prices one step is a big fall: 66/1 to 50/1 is 24%.
- A price that is missing from one look is not a move. When more than three bookmakers price a race, and half of them or
  fewer have a price for a horse at two looks in a row, it says that the horse has most likely come out. If no bookmaker
  has a price for the race any more, it says that the race may have been called off.
- It leaves a race alone from the off.

## Live prices

1. [Sign up][signup] and copy your key. Free gives you 50,000 tokens for 14 days, with no card, and then none until you
   choose a plan.
2. Write your lines in `alerts.txt`.
3. Run `python3 price_alerts.py --live`. It asks for your key and hides it as you paste, so nothing
   shows. On Windows, right-click to paste.

It works for as long as it is running and your computer is awake. For alerts on your phone, set one of these first:

- **Discord.** In a server of your own, open Server Settings, Integrations, Webhooks, make one, and press Copy Webhook
  URL. That goes in `DISCORD_WEBHOOK_URL`.
- **Telegram.** Send `/newbot` to @BotFather, and the token it gives you goes in `TELEGRAM_BOT_TOKEN`. Send your new bot
  a message, because it can't write to you first. Then open `https://api.telegram.org/bot<token>/getUpdates` in your
  browser, and the number after `"chat":{"id":` goes in `TELEGRAM_CHAT_ID`.

To set one in a Mac or Linux terminal, type this and press Enter. Then paste the address, which doesn't show, and press
Enter again:

```sh
read -s DISCORD_WEBHOOK_URL; export DISCORD_WEBHOOK_URL
```

In PowerShell on Windows it is `$env:DISCORD_WEBHOOK_URL = Read-Host "Address"`. For Telegram, do it twice, with each of
its two names. It lasts until you close that window, so run the program in the same one.

Then `python3 price_alerts.py --test` sends one message to try it. Set `ODDSRELAY_KEY` in the same way and you aren't
asked for your key. The program never prints or saves a key, a token or an address.

## What it costs

On 27 December 2026 it cost 1 token to find the horses at the start, then 1 for each look at up to seven races, and 2 at
eight. A look when no price has changed is free. It looks once a minute, and it says what that costs before the first look. It
stops at 1,000 tokens a day, and it looks less often when they wouldn't last.

Starter and Pro are for personal use only. Showing live prices to other people, or using them in a business, needs
[Enterprise][enterprise]. A business can try the data on the free trial first.

| Option | What it does |
|---|---|
| `--bookmakers "bet365, sky bet"` | Only tells you when one of these has your price. The others are still read, to spot a mistake |
| `--every 300` | The seconds between two looks. It starts at 60 |
| `--max-tokens 2000` | The most tokens to spend in a day. It starts at 1,000 |
| `--recording` | The recorded day again, when you have a key |

## What it can't do

- It knows the win market in British and Irish racing. It has no football, no each-way terms and no exchanges.
- It asks for 20 bookmakers. To change them, edit the list at the top of `price_alerts.py`.
- It doesn't place a bet or say whether a price is worth taking. Prices move, so one can be gone when you get there, and
  you can lose the money you bet.

The recorded day is Saturday 12 December 2026: 40 races at 18 bookmakers, every ten minutes from 07:00 to 18:00. It is
not live, and a gap in it doesn't mean that a bookmaker had no price. The look at which a horse's prices have gone is
not the official time it came out. All of it is in
[uk-horse-racing-odds](https://github.com/oddsrelay/uk-horse-racing-odds) as CSV files. To run the tests, type
`python3 -m unittest`. They need no network and no key.

## Licence

The recording is licensed under [CC BY 4.0](data/LICENSE): use, change and share it, as long as you name OddsRelay with
a link. Attribution: OddsRelay (https://oddsrelay.io). The code is under the [MIT License](LICENSE). The prices you read
with your own key come under your OddsRelay plan.

18+. This is data, not betting advice. For help with gambling, see [GamCare](https://www.gamcare.org.uk) or call the
National Gambling Helpline on 0808 8020 133.

[home]: https://oddsrelay.io/?utm_source=github&utm_medium=readme&utm_campaign=odds-price-alerts
[docs]: https://oddsrelay.io/docs?utm_source=github&utm_medium=readme&utm_campaign=odds-price-alerts
[pricing]: https://oddsrelay.io/pricing?utm_source=github&utm_medium=readme&utm_campaign=odds-price-alerts
[signup]: https://app.oddsrelay.io/signup?utm_source=github&utm_medium=readme&utm_campaign=odds-price-alerts
[enterprise]: https://oddsrelay.io/enterprise?utm_source=github&utm_medium=readme&utm_campaign=odds-price-alerts
