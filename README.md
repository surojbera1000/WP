# WhatsApp Number Store Bot

Telegram bot that sells WhatsApp virtual numbers (India +91 at ₹25 by default) from a wallet balance.
Users top up with UPI (FamPay or any UPI app) and submit the Transaction ID; an admin verifies and approves.

## Features

- `/start` welcome screen with name, User ID, balance, referrals and a coloured inline menu
- WhatsApp → country → info screen (price, OTP window, cancel lock, refund policy) → Purchase
- OTP is polled automatically and shown in the order card plus a notification
- Refunds: no OTP in 20 min (auto), user cancel after the 2 min lock, supplier/stock failure
- No refund after the OTP is delivered
- Wallet: UPI deposit with an auto-generated QR (amount pre-filled) and Transaction ID verification
- Referral: link `t.me/<bot>?start=ref_<id>`, referrer earns a % of every approved deposit
- Profile, order history, support/channel buttons, optional Digital Products link
- Admin: stats, approve/reject deposits, add/cut balance, ban, broadcast, prices, countries, settings

## Quick start (local, SQLite)

```bash
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # set BOT_TOKEN and ADMIN_IDS
python -m app
```

## Production (Docker + PostgreSQL)

```bash
cp .env.example .env      # set BOT_TOKEN, ADMIN_IDS, POSTGRES_PASSWORD
docker compose up -d --build
docker compose logs -f bot
```

## First setup from Telegram (admin)

```
/set store_name MY STORE
/set support_username mysupport
/set channel_username mychannel
/set upi_id yourname@fam
/set upi_name Your Name
/set min_deposit 10
/set referral_percent 5
/setprice IN 25
```
Send `/admin` to see every admin command.

## Number supplier

### BurstOTP (default)

```
SUPPLIER=burstotp
SUPPLIER_API_URL=http://burstotpapi.qd.je:8080
SUPPLIER_API_KEY=AK_...   # from the SuperXPanel bot: Developer API -> API key
```

- Billing is **pay-on-success**: you are charged only when an OTP actually arrives. Ordering a
  number and cancelling it (or letting it expire) with no OTP costs nothing. The bot already
  refunds the customer whenever no OTP is delivered, so a failed number loses money for no one.
- WhatsApp India costs about ₹8 per delivered OTP (with the account's API discount). The seeded
  sell price is ₹25, so profit is roughly ₹17 per OTP. Change it with `/setprice IN 25`.
- `Whatsapp(NoGuarante)` means the OTP is not guaranteed; the auto-refund covers that case.
- The seeded India row maps to BurstOTP service `Whatsapp(NoGuarante)`. If BurstOTP renames it,
  update with `/setservice IN <new name>`. Add other BurstOTP services (Instagram, Amazon, …) with
  `/addcountry` then `/setservice`.
- Optional `SUPPLIER_SERVER_ID=0..8` pins orders to one cluster; leave empty for the random pool.
- Keep your BurstOTP wallet topped up; if it runs out, purchases show "out of stock" and the
  customer is refunded.

### SMS-Activate compatible suppliers

```
SUPPLIER=smsactivate
SUPPLIER_API_URL=https://<supplier>/stubs/handler_api.php
SUPPLIER_API_KEY=...
```
For these, run `/addcountry IN +91 <their_country_id> 25 India` and `/setservice IN wa`.

`SUPPLIER=none` blocks purchases (no balance taken). `SUPPLIER=fake` is for testing only.

## Deposits (FamPay / UPI)

FamPay has no public API, so deposits are verified manually:

1. User enters an amount, pays to your UPI ID (QR shown with the amount) and sends the Transaction ID / UTR.
2. Admins get a message with Approve / Reject buttons. Check the ID in the FamPay app first.
3. If the user paid a different amount: `/approve <id> <amount>`.

Each Transaction ID can be used only once.

## Project layout

```
app/
  __main__.py        entry point (polling)
  config.py          .env settings
  db/                models + session + first-run seed (WhatsApp India ₹25)
  services/          wallet, orders, deposits, users, admin, store_settings
  suppliers/         supplier interface, SMS-Activate client, fake, none
  handlers/          start, shop, wallet, account, admin, fallback
  worker.py          OTP polling, expiry refunds, stuck-order recovery
  keyboards.py, texts.py, middlewares.py, utils.py
```

## Notes

- Money is stored as `Numeric(12,2)`; balance changes use conditional SQL updates, so the balance can't go negative and a refund can't happen twice.
- FSM state (deposit flow) is in memory; a restart only clears half-finished deposit inputs.
- Run a single bot instance (the worker is in-process).
- Check local law and WhatsApp/Telegram terms before selling virtual numbers.
