"""Offline regression tests. Run python3 -B test_replay.py from this directory."""
import unittest
from datetime import datetime, timezone

if __package__:
    from . import replay
else:
    import replay


def epoch(day=12, hour=8, minute=15):
    return int(datetime(2026, 1, day, hour, minute, tzinfo=timezone.utc).timestamp())


T = epoch()  # Monday
O = 200000  # Bid price in cents. No broker data is used.
CASH = 100000.


def impulse(end=T, side=1):
    """230 hours of M5 history. An impulse ends on the last M15 close."""
    count = 230 * 12
    bars = []
    for i in range(count):
        op = O + side * i
        close = op + side * (100 if i == count - 1 else 1)
        bars.append((end - (count - i)*300, op, max(op+2, close),
                     min(op-2, close), close, 27))
    return bars


def bar(t=T, op=O, high=None, low=None, close=None, spread=27, valid=True):
    return (t, op, op if high is None else high, op if low is None else low,
            op if close is None else close, spread, valid, replay.stamp(t).strftime('%Y-%m'))


def run_trade(rows, side=1, dist=340, cost='base', capital=CASH, repeat=False):
    # At CASH and dist=340, risk budget = $80. $400 planned risk/lot -> 0.20 lot.
    times = [r[0] for r in rows] if repeat else [rows[0][0]]
    return replay.simulate(rows, {t:(side, dist, 3) for t in times}, cost, capital)


class SignalTests(unittest.TestCase):
    def test_long_uses_just_closed_bar_and_closed_h1(self):
        bars = impulse()
        offers = replay.build(bars)
        self.assertIn(T, offers['long'])
        side, stop, _ = offers['long'][T]
        # 13 ranges of 6, followed by 104. 4 * (182/14) = 52 cents.
        self.assertEqual((side, stop), (1, 52))
        self.assertNotIn(T, replay.build(bars[:-1])['long'])
        self.assertNotIn(T, offers['h1'])  # Not an exact hour boundary.
        # Reverse the rest of the forming H1, including the entry M5 bar.
        future = [(T+300*j, O, O+5, O//2, O//2, 99) for j in range(9)]
        changed = replay.build(bars + future)
        for plan, signals in offers.items():
            self.assertEqual(signals, {t:v for t,v in changed[plan].items() if t<=T}, plan)

    def test_short_impulse_rejected_by_long_only(self):
        offers = replay.build(impulse(side=-1))
        self.assertEqual(offers['v310'][T][0], -1)
        for name, kind, _, _ in replay.PLANS:
            if kind == 'long':
                self.assertNotIn(T, offers[name])

    def test_required_previous_hour_cannot_be_substituted(self):
        hour = T - T % 3600
        bars = [row for row in impulse() if not hour-3600 <= row[0] < hour]
        self.assertNotIn(T, replay.build(bars)['long'])

    def test_session_boundaries_by_entry_time(self):
        for day, hour, minute, allowed in ((12,6,45,False), (12,7,0,True),
                (12,18,45,True), (12,19,0,False), (16,13,45,True),
                (16,14,0,False), (17,10,0,False)):
            t = epoch(day,hour,minute)
            with self.subTest(t=t):
                self.assertEqual(t in replay.build(impulse(t))['long'], allowed)


class ExecutionTests(unittest.TestCase):
    def test_only_prior_completed_spread_used(self):
        rows = [(t,O,O,O,O,s) for t,s in
                [(T-300,35), (T,500), (T+300,1), (T+600,1), (T+1200,1)]]
        for cost, first, floor in [('base',35,27), ('stress',45,45)]:
            prepared = replay.prepare(rows, cost, T, T+1500)
            self.assertEqual([r[5:7] for r in prepared],
                             [(first,True), (500,True), (floor,True), (55,False)])

    def test_spread_and_gap_filter_do_not_consume_attempt(self):
        rows = [bar(spread=51), bar(T+300,valid=False),
                bar(T+600,spread=50,low=O-400)]
        result = run_trade(rows, repeat=True)
        self.assertEqual(result['flags']['filtered'], 2)
        self.assertEqual(result['flags']['orders'], 1)
        self.assertEqual(result['flags']['maxday'], 1)

    def test_daily_cap_and_reset(self):
        rows = [bar(T+300*i, low=O-500) for i in range(5)]
        rows += [bar(T+86400, low=O-500)]
        result = run_trade(rows, repeat=True)
        self.assertEqual(result['trades'], 4)
        self.assertEqual(result['flags']['maxday'], 3)
        self.assertFalse(result['halt'])

    def test_no_second_position_or_reentry_on_exit_bar(self):
        rows = [bar(), bar(T+300), bar(T+600,low=O-500)]
        result = run_trade(rows, repeat=True)
        self.assertEqual((result['flags']['orders'], result['trades'], result['open']), (1,1,0))

    def test_slippage_both_fills_and_fee(self):
        for cost, spread, slip in [('base',27,5),('stress',45,20)]:
            with self.subTest(cost=cost):
                result = run_trade([bar(high=O+1200,spread=spread)], cost=cost)
                expected = 100 * (340*3 - 2*slip - 20) * .2 / CASH
                self.assertAlmostEqual(result['realized'], expected)
                self.assertEqual(result['wins'], 1)

    def test_stop_first_on_ambiguous_m5(self):
        for side in (-1,1):
            with self.subTest(side=side):
                result = run_trade([bar(high=O+1200,low=O-1200)],side)
                self.assertEqual(result['flags']['both'], 1)
                self.assertAlmostEqual(result['net'], -.074)
                self.assertEqual(result['wins'], 0)

    def test_short_closes_on_ask(self):
        # Bid high 312 cents above open -> ask +339; the next cent triggers SL.
        first = bar(high=O+312)
        self.assertEqual(run_trade([first],-1)['open'], 1)
        result = run_trade([first,bar(T+300,high=O+313)],-1)
        self.assertAlmostEqual(result['realized'], -.074)

    def test_stop_gap_fills_at_worse_open_target_gap_capped(self):
        loss = run_trade([bar(),bar(T+900,op=O-500,spread=55,valid=False)])
        self.assertEqual(loss['flags']['gap'], 1)
        self.assertAlmostEqual(loss['net'], -(500+27+10+20)*.2*100/CASH)
        win = run_trade([bar(),bar(T+900,op=O+1500,spread=55,valid=False)])
        self.assertAlmostEqual(win['net'], .198)

    def test_open_mark_excluded_from_realized(self):
        result = run_trade([bar(high=O+200,close=O+200)])
        self.assertEqual((result['open'],result['trades'],result['realized']), (1,0,0))
        self.assertAlmostEqual(result['net'], (200-27-5-20)*.2*100/CASH)

    def test_multi_day_financing_counted_once(self):
        rows = [bar(spread=45),bar(T+3*86400,op=O+1500,spread=55,valid=False)]
        no_carry = run_trade(rows,cost='stress')
        charged = run_trade(rows,cost='carry')
        self.assertAlmostEqual(no_carry['net']-charged['net'], 60*3*.2*100/CASH)


class RiskTests(unittest.TestCase):
    def test_risk_cuts_and_hard_stop(self):
        for eq, frac in [(100000,.0008),(98000,.0003),(96500,.0001),(95000,0),(94000,0)]:
            with self.subTest(eq=eq):
                self.assertAlmostEqual(replay.risk(eq,CASH,eq,False), eq*frac)

    def test_daily_and_peak_headroom(self):
        self.assertEqual(replay.risk(99000, CASH, CASH, False), 0)
        self.assertAlmostEqual(replay.risk(99003, CASH, CASH, False), 3)
        self.assertAlmostEqual(replay.risk(95001, CASH, 95001, False), 1)
        self.assertGreater(replay.risk(95001, CASH, 95001, True), 1)

    def test_min_lot_cannot_exceed_budget(self):
        result = run_trade([bar()],capital=1000)
        self.assertEqual((result['open'],result['trades']), (0,0))

    def test_peak_halt_latched_across_new_day_after_gap(self):
        rows = [bar(),bar(T+300,op=O-30000),bar(T+86400)]
        result = run_trade(rows,repeat=True)
        self.assertTrue(result['halt'])
        self.assertGreater(result['dd'], 5)
        self.assertEqual(result['flags']['orders'], 1)


if __name__ == '__main__':
    unittest.main()
