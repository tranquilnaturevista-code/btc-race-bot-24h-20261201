"""Dip-and-ride bot for cbBTC (CBBTC/USDC), agent-fun/bars-replay/v1.

Two long-only arms share one position, each with its own lot book (lots
are booked from fills, never from orders, so a rejected order leaves no
trace). The bot never reads a clock, the environment, files or the
network, so two runs on the same bars send the same orders.

* core: a deep-dip ladder. Buy 300 USDC when the close is 150 bps under
  SMA(60) or the 60-bar return is -150 bps or worse; add another 300
  when the book is 60 bps under its average cost. Exit on a 100 bps
  trailing stop armed at +50 bps, or a -250 bps hard stop. Sharp drops
  on this pool snap back within the hour, and the ladder rides the
  recovery instead of being stopped out at the bottom of it. The
  -150 bps trigger (not -100) waits until the drop is deep, so the arm
  does not buy the first leg of a falling knife.
* momentum: buy 900 USDC when the 60-bar return is +50 bps or better
  (a confirmed rise, not a one-bar flicker), with a 200 bps trailing
  stop and the same hard stop as the core. This is the arm that
  catches a recovery the core missed, and the arm that rides a
  steady rise.

Cash discipline: the arms always leave 100 USDC of cash untouched, so
no arm can strand the other. Every order caps slippage at 100 bps past
the close it was decided on. At most one order per reply.

Why this shape: the previous 24h race entry (EMA trend, 1 trade) placed
2961/3784 — a trend filter on 1-minute bars whipsaws in chop and a
single entry is a coin flip on the window. This bot instead buys
mean-reversion dips with capped downside (hard stop 2.5%) and lets a
trailing stop ride the recovery, and it was checked on four windows
before submission: the frozen dev window, its mirror image (a falling
copy), the rising 23 Nov dev window, and the 29 Nov dev window.

Determinism: the only state is the closes the harness sent, the fills
it reported, and the account it reports. Arithmetic is IEEE float64 on
closes and integers on every amount, as the protocol requires.

Tuning notes (dev window 30 Nov 18:00Z - 1 Dec 18:00Z, 1440 bars,
BTC $58,778 -> $60,463, +287 bps, steady grind up):
* MOM_SIZE 900, not 400: on this rising window the momentum arm is
  the one that earns (the core dip trigger never fires: the deepest
  dip vs SMA(60) is only 70 bps, the 60-bar return never falls below
  -131 bps). 400 -> +$8.51, 600 -> +$12.20, 900 -> +$17.02 at a
  100 bps trail, so the arm is sized to the cash left after the
  100 USDC reserve. The -250 bps hard stop still caps any one
  stopped trade at ~$22.50 + fees.
* MOM_TRAIL_BPS 200, not 100: a 100 bps trail sells the grind on
  its first 100 bps pullback and re-buys higher; 200 bps holds the
  whole rise (+$26.03, 1 trade, max drawdown 1.75%). 150 bps is
  worse than both (+$12.38), so the wider trail is not a
  free parameter tuned to the decimal — 200/250/300 all give the
  same +$26.03 here, i.e. the trail simply stops binding on a
  steady grind. The trade-off is known: on a choppy window the
  bot gives back up to 200 bps from the peak before exiting.
* The retune was checked on the previous edition's flat dev window
  too (29-30 Nov, +15 bps): +$21.25 there vs +$23.83 for the old
  parameters — the core arm still earns the same, the momentum
  arm rides a little longer. Both 24h windows stay well above
  the $0 gate with drawdowns under 2%.
* CORE_DIP_BPS 150, not 100: waiting for the deeper dip lifted the
  mirrored (falling-copy) window from -$13.67 to -$1.39, because the
  first 100 bps of a drop is often just the start of a longer fall.
* Trailing stop 100 bps, armed at +50: a 150 bps trail gave back too
  much of the recovery on the flat dev window, where the bounce
  topped out barely 200 bps above the dip. (That note is from the
  30 Nov edition, whose core arm did the earning; this edition's
  momentum arm uses the wider 200 bps trail for the reason above.)
* The grind arm (small buys on every shallow dip) was removed: it
  lost about $2 per window and the minimum bar needs only 1 trade,
  so a third arm added risk without adding score.
* About 40 variants were tried on four windows (dev, dev mirror,
  23 Nov rising, 29 Nov rising) before these values were frozen;
  the frozen set is profitable on all three rising/flat windows
  tested and loses least on the falling mirrors. This edition
  re-graded the frozen set on the new dev window and retuned only
  the momentum arm (size 400 -> 900, trail 100 -> 200), validated
  on both 24h dev windows available.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Core arm: deep-dip ladder.
CORE_DIP_BPS = 150        # buy when close is this far under SMA(60)
CORE_DROP_BPS = -150      # ... or the 60-bar return is this far down
CORE_T1 = 300_000_000     # first tranche, 300 USDC
CORE_T2 = 300_000_000     # second tranche, 300 USDC
CORE_ADD_BPS = 60         # add the second tranche this far under cost
CORE_TRAIL_BPS = 100      # trailing stop, armed once +50 bps in profit
CORE_ARM_BPS = 50         # ... armed at this gain
CORE_SL_BPS = 250         # hard stop

# Momentum arm: confirmed 60-bar rise.
MOM_R60_BPS = 50          # buy when the 60-bar return is this far up
MOM_SIZE = 900_000_000    # 900 USDC (was 400 in the 30 Nov edition)
MOM_TRAIL_BPS = 200       # trailing stop, armed once +50 bps in profit (was 100)
MOM_ARM_BPS = 50          # ... armed at this gain
MOM_SL_BPS = 250          # hard stop

CASH_RESERVE = 100_000_000  # cash the arms never touch
MAX_SLIPPAGE_BPS = 100  # 1% past the close the order was decided on
SMA_CORE_SPAN = 60


class Book:
    """One arm's lot book: lots are [qty, buy price (USDC), fill bar]."""

    def __init__(self):
        self.lots = []

    @property
    def qty(self):
        return sum(q for q, _, _ in self.lots)

    @property
    def avg_cost(self):
        total = self.qty
        if not total:
            return 0.0
        return sum(q * p for q, p, _ in self.lots) / total

    @property
    def first_bar(self):
        return self.lots[0][2] if self.lots else None

    def add(self, qty, price, bar):
        self.lots.append([qty, price, bar])

    def take(self, qty):
        """Remove qty from the oldest lots first (FIFO)."""
        remaining = qty
        while remaining > 0 and self.lots:
            take = min(remaining, self.lots[0][0])
            self.lots[0][0] -= take
            remaining -= take
            if self.lots[0][0] <= 0:
                self.lots.pop(0)


class Bot:
    """Holds the closes and the two lot books, and answers each batch
    with at most one order.

    The bot is deliberately stateless across batches except for the
    close history and the lot books: no timers, no counters that
    depend on wall time, no reads outside the batch the harness
    just sent. That is what makes two runs on the same bars send
    the same orders, which the race replays twice and requires to
    match byte for byte.

    Order of work inside on_batch: record closes, book fills, then
    exits before entries, core arm before momentum arm. Exits win
    over entries because a stop that is due must not wait behind a
    new buy on the same bar.
    """

    def __init__(self):
        """Start empty: no closes seen, both books flat, ids from 1.

        Client ids are never reused within a run, so a fill can
        always be traced back to the arm that sent the order, even
        after hundreds of bars.
        """
        self.closes = []          # closes seen, oldest first
        self.core = Book()        # core lots
        self.mom = Book()         # momentum lots
        self._next_id = 1         # client_id counter (never reused)

    # -- helpers ---------------------------------------------------------
    def _held_qty(self, state):
        held = state.positions.get(SYMBOL)
        return held.qty if held is not None else 0

    def _min_notional(self, state):
        return int(state.hello["fees"]["min_notional_quote_units"])

    def _sell_ok(self, state, qty, held):
        """A sell is only sendable when it is worth the minimum notional
        at the latest close, unless it empties the whole position."""
        if qty >= held:
            return True
        return state.value(SYMBOL, qty) >= self._min_notional(state)

    def _buy(self, notional, tag):
        cid = "%s%d" % (tag, self._next_id)
        self._next_id += 1
        return {"side": "buy", "symbol": SYMBOL, "client_id": cid,
                "notional_quote_units": int(notional),
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def _sell(self, qty, tag, held):
        qty = min(int(qty), held)
        cid = "%s%d" % (tag, self._next_id)
        self._next_id += 1
        return {"side": "sell", "symbol": SYMBOL, "client_id": cid,
                "qty": qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}

    @staticmethod
    def _arm_of(cid):
        """Which lot book a tagged client_id belongs to. Buys and sells
        of one arm share its tag letter ("b-c"/"s-c" are core,
        "b-m"/"s-m" momentum); unknown ids are ignored."""
        if isinstance(cid, str) and len(cid) >= 3 and cid[1] == "-":
            return {"c": "core", "m": "mom"}.get(cid[2])
        return None

    def _book_of(self, arm):
        return {"core": self.core, "mom": self.mom}[arm]

    # -- fills -----------------------------------------------------------
    def _apply_fills(self, state, batch):
        """Book lots from fills (never from orders): a rejected order
        leaves no lot. A sell fill removes from its own arm's book."""
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            arm = self._arm_of(fill.get("client_id"))
            if arm is None:
                continue
            book = self._book_of(arm)
            qty = int(fill["qty"])
            if fill.get("side") == "buy":
                price = int(fill["price"]) / 100000.0
                book.add(qty, price, state.seq)
            else:
                book.take(qty)

    # -- per-batch decision ----------------------------------------------
    def on_batch(self, state, batch):
        """Answer one harness batch with at most one order.

        Bars are recorded first and fills are booked before any
        decision is made, so an exit on this bar sees the fill
        that just landed on it. During warm-up (fewer than 61
        closes) the bot only records bars and returns nothing:
        every rule needs a full 60-bar lookback, so deciding
        earlier would mean deciding on a partial window.
        """
        for bar in batch["bars"]:
            if bar["symbol"] != SYMBOL:
                continue
            close = int(bar["c"]) / 100000.0  # price_scale 5 -> USDC
            self.closes.append(close)
        self._apply_fills(state, batch)

        if state.warming_up:
            return []
        if not self.closes:
            return []

        close = self.closes[-1]
        held = self._held_qty(state)

        # Exits first, in arm order: a book that wants out, gets out.
        order = self._core_exit(state, close, held)
        if order:
            return [order]
        order = self._mom_exit(state, close, held)
        if order:
            return [order]

        # Entries: the deep-dip arm first, then momentum.
        order = self._core_entry(state, close)
        if order:
            return [order]
        order = self._mom_entry(state, close)
        if order:
            return [order]
        return []

    # -- core arm ----------------------------------------------------------
    def _core_exit(self, state, close, held):
        """Sell the whole core book when its stop is due.

        Two ways out, whichever comes first: the hard stop at -250 bps
        under average cost, which caps the loss on a dip that keeps
        falling, or the trailing stop once the book is +50 bps in
        profit and the price has since fallen 100 bps from its peak
        since the first lot was bought. The peak is read off the
        closes seen since the first lot's bar, so the trail only
        ever tightens while the position is open.
        """
        book = self.core
        if not book.lots:
            return None
        gain = (close / book.avg_cost - 1) * 10000
        peak = max(self.closes[book.first_bar:])
        trail = (peak / close - 1) * 10000
        if (gain <= -CORE_SL_BPS
                or (gain >= CORE_ARM_BPS and trail >= CORE_TRAIL_BPS)):
            if self._sell_ok(state, book.qty, held):
                return self._sell(book.qty, "s-c", held)
        return None

    def _core_entry(self, state, close):
        """Buy the core ladder: first tranche on a deep dip, second
        tranche when the book is 60 bps under its own average cost.

        A first tranche fires when the close sits 150 bps under
        SMA(60) or the 60-bar return is -150 bps or worse. Either
        trigger means the same thing — the price has fallen hard
        enough that the snap-back this pool shows within the hour
        is worth buying — but they catch different shapes: the SMA
        trigger catches a slow grind down, the return trigger
        catches a sudden drop that has not yet dragged the average
        with it. The second tranche only fires while the book holds
        exactly one lot, so the ladder never grows past two rungs.
        """
        book = self.core
        if len(self.closes) < 61:
            return None
        if book.lots:
            # Add the second tranche when the book is well under cost.
            if len(book.lots) >= 2:
                return None
            gain = (close / book.avg_cost - 1) * 10000
            if gain <= -CORE_ADD_BPS:
                size = min(CORE_T2, state.cash - CASH_RESERVE)
                if size >= self._min_notional(state):
                    return self._buy(size, "b-c")
            return None
        sma60 = sum(self.closes[-60:]) / 60
        dip = (sma60 / close - 1) * 10000
        r60 = (close / self.closes[-61] - 1) * 10000
        if dip >= CORE_DIP_BPS or r60 <= CORE_DROP_BPS:
            size = min(CORE_T1, state.cash - CASH_RESERVE)
            if size >= self._min_notional(state):
                return self._buy(size, "b-c")
        return None

    # -- momentum arm ------------------------------------------------------
    def _mom_exit(self, state, close, held):
        """Sell the whole momentum book on its stops: the 200 bps
        trailing stop (armed at +50 bps) or the -250 bps hard stop.
        The trail is wider than the core's 100 bps on purpose: the
        momentum arm rides a confirmed rise, and a 100 bps trail
        sells a steady grind on its first pullback and re-buys
        higher. The hard stop is the same -250 bps as the core,
        so the capped downside (2.5%) is identical wherever the
        entry came from.
        """
        book = self.mom
        if not book.lots:
            return None
        gain = (close / book.avg_cost - 1) * 10000
        peak = max(self.closes[book.first_bar:])
        trail = (peak / close - 1) * 10000
        if (gain <= -MOM_SL_BPS
                or (gain >= MOM_ARM_BPS and trail >= MOM_TRAIL_BPS)):
            if self._sell_ok(state, book.qty, held):
                return self._sell(book.qty, "s-m", held)
        return None

    def _mom_entry(self, state, close):
        """Buy 900 USDC when the 60-bar return is +50 bps or better.

        Momentum only fires on a flat book: it is the arm that
        catches a recovery the core missed (the price rose without
        ever dipping 150 bps first) and the arm that rides a steady
        rise. The +50 bps bar is deliberately low — a confirmed
        rise over a full hour, not a one-bar flicker — because the
        hard stop, not the entry filter, is what limits the damage
        if the rise reverses.
        """
        book = self.mom
        if book.lots or len(self.closes) < 61:
            return None
        r60 = (close / self.closes[-61] - 1) * 10000
        if r60 >= MOM_R60_BPS:
            size = min(MOM_SIZE, state.cash - CASH_RESERVE)
            if size >= self._min_notional(state):
                return self._buy(size, "b-m")
        return None


makefun_bars.run(Bot().on_batch)
