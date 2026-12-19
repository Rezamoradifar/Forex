// ForexMomentumDemo 2.00 | EURUSD H1 | Demo and Strategy Tester
// Mixed research results. Start in observation mode. No live-account support.
// Dedicated DEMO account, one terminal, one EA instance. Never a real account.
// Closed H1 impulse in EMA20/50/200 order. Stop 2 ATR(14), target 3R.
// Daily/peak limits stop NEW entries only: existing positions retain their SL/TP.
// Day reference = first observed equity of each broker-server day, not midnight.
// Deposits, withdrawals, other trading, deleted globals, or another terminal
// invalidate the risk-state assumptions. Persisted peak halt has no auto-reset.
// MaxEntriesPerDay limits reserved entry ATTEMPTS; failed attempts also count.
// Commission is account-currency cost per 1.0 lot, both sides combined.
// Slippage is an estimate, not a guarantee of execution or maximum loss.
#property strict
#property version "2.00"
#property description "Demo/tester-only research EA. No profitability claim."

#include <Trade/Trade.mqh>

input bool   EnableDemoOrders = false;  // Tester can trade; demo requires true
input double RiskPercent = 0.25;        // Planned risk, including cost estimates
input double DailyLossPercent = 1.0;    // Stop new entries until next server day
input double PeakDrawdownPercent = 5.0; // Latched; no automatic reset
input int    MaxEntriesPerDay = 1;
input int    MaxSpreadPoints = 20;      // Configure for the broker's symbol
input uint   SlippageBufferPoints = 20; // Applied to entry AND stop-exit estimate
input double RoundTripCommissionPerLot = 20.0; // Example only; configure correctly
input ulong  MagicNumber = 2026121902;

const ENUM_TIMEFRAMES SIGNAL_TF = PERIOD_H1;
const int FAST_EMA = 20, SLOW_EMA = 50, ANCHOR_EMA = 200, ATR_PERIOD = 14;
const double STOP_ATR = 2.0, REWARD_RISK = 3.0;

CTrade trade;
int hFast = INVALID_HANDLE, hSlow = INVALID_HANDLE, hAnchor = INVALID_HANDLE;
int instanceFile = INVALID_HANDLE;
bool tester = false, stateOK = false, dailyHalt = false, peakHalt = false;
long accountLogin = 0;
string accountServer, prefix;
int stateDay = 0, entries = 0;
double dayEquity = 0.0, peakEquity = 0.0;
datetime lastBar = 0;

bool Positive(const double value)
{
   return MathIsValidNumber(value) && value > 0.0;
}

uint TextHash(const string text)
{
   uint hash = 2166136261;
   for(int i = 0; i < StringLen(text); ++i)
      hash = (hash ^ (uint)StringGetCharacter(text, i)) * 16777619;
   return hash;
}

bool EnvironmentAllowed()
{
   if((bool)MQLInfoInteger(MQL_TESTER)) return true;
   return AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO;
}

bool SameAccount()
{
   return AccountInfoInteger(ACCOUNT_LOGIN) == accountLogin &&
          AccountInfoString(ACCOUNT_SERVER) == accountServer;
}

int ServerDay()
{
   datetime now = TimeCurrent();
   MqlDateTime t;
   if(now <= 0 || !TimeToStruct(now, t)) return 0;
   return t.year * 10000 + t.mon * 100 + t.day;
}

void Status(const string text)
{
   Comment("EURUSD MOMENTUM 2.00\n", text,
           "\nH1 EMA20/50/200 | ATR14 | research only",
           "\nEntry attempts today: ", entries, "/", MaxEntriesPerDay,
           " | Daily halt: ", dailyHalt, " | Peak halt: ", peakHalt,
           "\nLimits stop new entries only. Gaps can exceed planned risk.");
}

// Persist invalid marker, then fields, then valid marker in separate flushes.
// Detected partial state fails closed; this is not a transactional database.
bool SaveState()
{
   if(tester) return true;
   if(GlobalVariableSet(prefix + ".valid", 0.0) == 0) return false;
   GlobalVariablesFlush();
   bool ok = true;
   if(GlobalVariableSet(prefix + ".day", stateDay) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".equity", dayEquity) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".peak", peakEquity) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".entries", entries) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".dailyhalt", dailyHalt ? 1.0 : 0.0) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".peakhalt", peakHalt ? 1.0 : 0.0) == 0) ok = false;
   if(GlobalVariableSet(prefix + ".bar", (double)lastBar) == 0) ok = false;
   GlobalVariablesFlush();
   if(ok && GlobalVariableSet(prefix + ".valid", 1.0) == 0) ok = false;
   GlobalVariablesFlush();
   return ok;
}

bool Commit()
{
   stateOK = SaveState();
   if(!stateOK) Print("State persistence failed; new entries blocked.");
   return stateOK;
}

bool LoadState()
{
   const int today = ServerDay();
   const double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(today <= 0 || !Positive(equity)) return false;
   string fields[] = {"day", "equity", "peak", "entries", "dailyhalt", "peakhalt", "bar"};
   bool exists = false;
   if(!tester)
   {
      exists = GlobalVariableCheck(prefix + ".valid");
      for(int i = 0; i < ArraySize(fields); ++i)
      {
         const bool fieldExists = GlobalVariableCheck(prefix + "." + fields[i]);
         if(fieldExists != exists) return false;
      }
   }
   if(exists)
   {
      if(GlobalVariableGet(prefix + ".valid") != 1.0) return false;
      double d = GlobalVariableGet(prefix + ".day");
      double n = GlobalVariableGet(prefix + ".entries");
      double dh = GlobalVariableGet(prefix + ".dailyhalt");
      double ph = GlobalVariableGet(prefix + ".peakhalt");
      double bar = GlobalVariableGet(prefix + ".bar");
      dayEquity = GlobalVariableGet(prefix + ".equity");
      peakEquity = GlobalVariableGet(prefix + ".peak");
      if(!MathIsValidNumber(d) || d != MathFloor(d) || d < 20000101 || d > today ||
         !MathIsValidNumber(n) || n != MathFloor(n) || n < 0 || n > 1000000 ||
         (dh != 0.0 && dh != 1.0) || (ph != 0.0 && ph != 1.0) ||
         !MathIsValidNumber(bar) || bar < 0 || bar > (double)TimeCurrent() ||
         !Positive(dayEquity) || !Positive(peakEquity)) return false;
      stateDay = (int)d;
      entries = (int)n;
      dailyHalt = (dh == 1.0);
      peakHalt = (ph == 1.0);
      lastBar = (datetime)bar;
      return true;
   }
   // Fresh baselines cannot be created around an existing position/order.
   if(PositionsTotal() != 0 || OrdersTotal() != 0) return false;
   stateDay = today;
   dayEquity = equity;
   peakEquity = equity;
   entries = 0;
   dailyHalt = false;
   peakHalt = false;
   // On first attachment, wait for the next H1 bar rather than act mid-bar.
   lastBar = iTime(_Symbol, SIGNAL_TF, 0);
   return SaveState();
}

bool UpdateRiskState()
{
   if(!stateOK) return false;
   int today = ServerDay();
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(today < stateDay || today <= 0 || !Positive(equity)) return false;
   bool changed = false;
   if(today > stateDay)
   {
      stateDay = today;
      dayEquity = equity;
      entries = 0;
      dailyHalt = false;
      changed = true;
   }
   if(equity > peakEquity)
   {
      peakEquity = equity;
      changed = true;
   }
   if(!dailyHalt && equity <= dayEquity * (1.0 - DailyLossPercent / 100.0))
   {
      dailyHalt = true;
      changed = true;
      Print("Daily equity loss limit reached; new entries stopped for this server day.");
   }
   if(!peakHalt && equity <= peakEquity * (1.0 - PeakDrawdownPercent / 100.0))
   {
      peakHalt = true;
      changed = true;
      Print("Peak equity drawdown limit reached; new entries latched off.");
   }
   return changed ? Commit() : true;
}

bool IndicatorValue(const int handle, const int shift, double &value)
{
   double sample[1];
   if(CopyBuffer(handle, 0, shift, 1, sample) != 1) return false;
   value = sample[0];
   return Positive(value) && value != EMPTY_VALUE;
}

double TickDown(const double price, const double tickSize, const int digits)
{
   return NormalizeDouble(MathFloor(price / tickSize + 1e-8) * tickSize, digits);
}

double TickUp(const double price, const double tickSize, const int digits)
{
   return NormalizeDouble(MathCeil(price / tickSize - 1e-8) * tickSize, digits);
}

double PlannedLoss(const ENUM_ORDER_TYPE side, const double volume,
                   const double entry, const double stop, const double point)
{
   double buffer = SlippageBufferPoints * point;
   double worstEntry = entry + (side == ORDER_TYPE_BUY ? buffer : -buffer);
   double worstExit = stop + (side == ORDER_TYPE_BUY ? -buffer : buffer);
   double pnl = 0.0;
   if(!Positive(worstEntry) || !Positive(worstExit) ||
      !OrderCalcProfit(side, _Symbol, volume, worstEntry, worstExit, pnl) ||
      !MathIsValidNumber(pnl) || pnl >= 0.0) return -1.0;
   double loss = -pnl + RoundTripCommissionPerLot * volume;
   return Positive(loss) ? loss : -1.0;
}

double SizeTrade(const ENUM_ORDER_TYPE side, const double entry,
                 const double stop, const double point)
{
   double minVol = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxVol = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!Positive(minVol) || !Positive(maxVol) || maxVol < minVol ||
      !Positive(step) || !Positive(equity)) return 0.0;
   double budget = equity * RiskPercent / 100.0;
   double minLoss = PlannedLoss(side, minVol, entry, stop, point);
   if(!Positive(minLoss) || minLoss > budget) return 0.0;
   double limit = MathMin(maxVol, budget * minVol / minLoss);
   double volume = NormalizeDouble(MathFloor(limit / step) * step, 8);
   if(volume < minVol || volume > maxVol) return 0.0;
   double actualRisk = PlannedLoss(side, volume, entry, stop, point);
   if(!Positive(actualRisk) || actualRisk > budget) return 0.0;
   double margin = 0.0;
   double freeMargin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   if(!Positive(freeMargin) ||
      !OrderCalcMargin(side, _Symbol, volume, entry, margin) ||
      !MathIsValidNumber(margin) || margin < 0.0 || margin > freeMargin * 0.8)
      return 0.0;
   return volume;
}

// All prices and all three averages refer to the last completed candle or earlier.
int Direction(const double fast,const double slow,const double anchor,
              const double op,const double hi,const double lo,const double cl,
              const double atr,const int hour,const int weekday)
{
   if(weekday<1 || weekday>5 || hour<7 || hour>18 || (weekday==5 && hour>=14))
      return 0;
   double range=hi-lo;
   if(range<=0.0 || atr<=0.0 || cl<lo || cl>hi || op<lo || op>hi) return 0;
   double location=(cl-lo)/range;
   const double eps=1e-12;
   if(fast>slow && slow>anchor && cl-op>atr+eps && location>0.85+eps) return 1;
   if(fast<slow && slow<anchor && op-cl>atr+eps && location<0.15-eps) return -1;
   return 0;
}

bool ClosedSignal(const datetime bar,int &direction,double &atr)
{
   MqlRates rates[];
   ArraySetAsSeries(rates,true);
   if(CopyRates(_Symbol,SIGNAL_TF,1,ATR_PERIOD+1,rates)!=ATR_PERIOD+1) return false;
   double fast, slow, anchor;
   if(!IndicatorValue(hFast,1,fast) || !IndicatorValue(hSlow,1,slow) ||
      !IndicatorValue(hAnchor,1,anchor)) return false;
   if(iTime(_Symbol,SIGNAL_TF,0)!=bar || rates[0].time!=iTime(_Symbol,SIGNAL_TF,1)) return false;
   MqlDateTime t;
   if(!TimeToStruct(bar,t)) return false;
   double sum=0.0;
   for(int i=0;i<ATR_PERIOD;i++)
   {
      double prev=rates[i+1].close;
      if(!Positive(prev) || !Positive(rates[i].low) || !Positive(rates[i].high) ||
         rates[i].high<rates[i].low || rates[i+1].time>=rates[i].time) return false;
      sum+=MathMax(rates[i].high,prev)-MathMin(rates[i].low,prev);
   }
   atr=sum/ATR_PERIOD;
   if(!Positive(atr)) return false;
   direction=0;
   if(bar-rates[0].time==PeriodSeconds(SIGNAL_TF))
      direction=Direction(fast,slow,anchor,rates[0].open,rates[0].high,
                          rates[0].low,rates[0].close,atr,t.hour,t.day_of_week);
   return true;
}

int OnInit()
{
   tester = (bool)MQLInfoInteger(MQL_TESTER);
   if(!EnvironmentAllowed())
   {
      Print("Blocked: this research EA permits only DEMO accounts or Strategy Tester.");
      return INIT_FAILED;
   }
   if(SymbolInfoString(_Symbol,SYMBOL_CURRENCY_BASE)!="EUR" ||
      SymbolInfoString(_Symbol,SYMBOL_CURRENCY_PROFIT)!="USD" ||
      AccountInfoString(ACCOUNT_CURRENCY)!="USD" || _Digits!=5)
   {
      Print("Requires five-digit EURUSD and a USD demo/tester account.");
      return INIT_FAILED;
   }
   if(!Positive(RiskPercent) || RiskPercent > 0.25 ||
      !Positive(DailyLossPercent) || DailyLossPercent > 1.0 ||
      !Positive(PeakDrawdownPercent) || PeakDrawdownPercent > 5.0 ||
      RiskPercent >= DailyLossPercent || DailyLossPercent >= PeakDrawdownPercent ||
      MaxEntriesPerDay != 1 || MaxSpreadPoints < 1 ||
      SlippageBufferPoints > 100000 || !MathIsValidNumber(RoundTripCommissionPerLot) ||
      RoundTripCommissionPerLot < 0.0 || MagicNumber == 0)
      return INIT_PARAMETERS_INCORRECT;
   accountLogin = AccountInfoInteger(ACCOUNT_LOGIN);
   accountServer = AccountInfoString(ACCOUNT_SERVER);
   prefix = StringFormat("FRD1.%I64d.%u", accountLogin, TextHash(accountServer));
   if(!tester)
   {
      if(accountLogin<=0 || accountServer=="") return INIT_FAILED;
      // Exclusive handle guards the demo account in this terminal. Keep v1 risk state.
      instanceFile=FileOpen(prefix+".momentum.lock",FILE_BIN|FILE_READ|FILE_WRITE);
      if(instanceFile==INVALID_HANDLE)
      {
         Print("Another demo instance or lock error. No orders.");
         return INIT_FAILED;
      }
   }
   hFast = iMA(_Symbol, SIGNAL_TF, FAST_EMA, 0, MODE_EMA, PRICE_CLOSE);
   hSlow = iMA(_Symbol, SIGNAL_TF, SLOW_EMA, 0, MODE_EMA, PRICE_CLOSE);
   hAnchor = iMA(_Symbol, SIGNAL_TF, ANCHOR_EMA, 0, MODE_EMA, PRICE_CLOSE);
   if(hFast == INVALID_HANDLE || hSlow == INVALID_HANDLE || hAnchor == INVALID_HANDLE)
      return INIT_FAILED;
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(SlippageBufferPoints);
   trade.SetAsyncMode(false);
   if(!trade.SetTypeFillingBySymbol(_Symbol)) return INIT_FAILED;
   stateOK = LoadState();
   if(!stateOK)
   {
      Print("Missing/inconsistent risk state, unavailable account data, or non-flat fresh account. Entry blocked.");
      return INIT_FAILED;
   }
   if(!tester)
   {
      // Reattachment skips missed/current-bar signals, while retaining every
      // equity reference, limit latch, and today's reserved entry count.
      // If history is not ready (zero), OnTick consumes its first ready bar.
      datetime current=iTime(_Symbol,SIGNAL_TF,0);
      if(current>lastBar) lastBar=current;
      if(!Commit()) return INIT_FAILED;
   }
   Status(tester ? "Strategy Tester: simulated orders enabled" :
                  "DEMO: orders require EnableDemoOrders=true");
   return INIT_SUCCEEDED;
}

void OnTick()
{
   if(!EnvironmentAllowed() || !SameAccount())
   {
      Status("Account not permitted or changed: entry blocked; reattach on the intended demo.");
      return;
   }
   if(!UpdateRiskState()) { Status("Risk state unavailable: entry blocked"); return; }
   if(dailyHalt || peakHalt) Status("Equity limit active: new entries blocked");
   if(BarsCalculated(hFast)<221 || BarsCalculated(hSlow)<221 || BarsCalculated(hAnchor)<221)
   { Status("Waiting for indicator history"); return; }
   datetime bar = iTime(_Symbol, SIGNAL_TF, 0);
   if(bar <= 0 || bar <= lastBar) return;
   if(lastBar == 0)
   {
      lastBar = bar;
      if(!Commit()) Status("Unable to persist initial bar: entry blocked");
      else Status("Initial history ready: waiting for the next H1 bar");
      return;
   }
   double atr=0.0;
   int direction=0;
   if(!ClosedSignal(bar,direction,atr))
   { Status("Closed-bar indicator data unavailable"); return; }
   lastBar = bar;
   if(!Commit()) { Status("Unable to persist bar: entry blocked"); return; }
   // Consume each ready bar even when entry is blocked: closing a position
   // mid-hour must not trigger a late entry from an already observed crossover.
   if(dailyHalt || peakHalt) { Status("Equity limit active: new entries blocked"); return; }
   if(entries >= MaxEntriesPerDay) { Status("Daily entry-attempt limit reached"); return; }
   if(PositionsTotal() != 0 || OrdersTotal() != 0)
   { Status("Account has a position/order: no additional entry"); return; }
   if(direction==0) { Status("Waiting for trend, impulse and session"); return; }
   bool buy=direction>0;
   if(TimeCurrent()<bar || TimeCurrent()-bar>=60)
   { Status("Late first tick: skip this hour"); return; }
   MqlTick tick;
   double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   if(!SymbolInfoTick(_Symbol, tick) || !Positive(tick.bid) || !Positive(tick.ask) ||
      tick.ask < tick.bid || !Positive(point) || !Positive(tickSize) ||
      tick.time < bar || tick.time >= bar+60 || TimeCurrent() - tick.time > 60 ||
      (tick.ask - tick.bid) / point > MaxSpreadPoints + 1e-8)
   { Status("Invalid/stale quote or spread exceeds limit"); return; }
   double minDistance = (MathMax(0, SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL)) + 1) * point;
   ENUM_ORDER_TYPE side = buy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   double entry = buy ? tick.ask : tick.bid;
   double stop = buy ? TickDown(MathMin(entry - STOP_ATR * atr, tick.bid - minDistance), tickSize, digits)
                     : TickUp(MathMax(entry + STOP_ATR * atr, tick.ask + minDistance), tickSize, digits);
   double distance = MathAbs(entry - stop);
   double target = buy ? TickUp(entry + REWARD_RISK * distance, tickSize, digits)
                       : TickDown(entry - REWARD_RISK * distance, tickSize, digits);
   if(!Positive(stop) || !Positive(target) || !Positive(distance) ||
      (buy && (stop >= tick.bid || target <= tick.bid + minDistance)) ||
      (!buy && (stop <= tick.ask || target >= tick.ask - minDistance)))
   { Status("Stop/target geometry invalid"); return; }
   double volume = SizeTrade(side, entry, stop, point);
   if(!Positive(volume)) { Status("No valid size within risk/margin budget"); return; }
   if(!tester && !EnableDemoOrders)
   {
      string summary=StringFormat("Observation only: %s %.2f lots / SL %.5f / TP %.5f",
                                  buy ? "BUY" : "SELL", volume,stop,target);
      Status(summary);
      Print(summary);
      return;
   }
   // Recheck the account and restrictions immediately before any order request.
   if(!EnvironmentAllowed() || !SameAccount() || (!tester && !EnableDemoOrders) ||
      (!tester && (!MQLInfoInteger(MQL_TRADE_ALLOWED) || !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ||
                   !AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))) ||
      PositionsTotal() != 0 || OrdersTotal() != 0 || !UpdateRiskState() ||
      dailyHalt || peakHalt || entries >= MaxEntriesPerDay)
   { Status("Final entry check blocked the order"); return; }
   double finalBudget = AccountInfoDouble(ACCOUNT_EQUITY) * RiskPercent / 100.0;
   double finalRisk = PlannedLoss(side, volume, entry, stop, point);
   if(!Positive(finalBudget) || !Positive(finalRisk) || finalRisk > finalBudget)
   { Status("Final risk estimate exceeds budget"); return; }
   // Reserve BEFORE sending, so restart/failure cannot silently reset the count.
   ++entries;
   if(!Commit()) { Status("Unable to reserve entry attempt: blocked"); return; }
   if(!EnvironmentAllowed() || !SameAccount() || (!tester && !EnableDemoOrders))
   { Status("Immediate pre-send account check blocked the order"); return; }
   if(TimeCurrent()<bar || TimeCurrent()>=bar+60 || PositionsTotal()!=0 || OrdersTotal()!=0)
   { Status("Window or account state changed: skip"); return; }
   bool sent = buy ? trade.Buy(volume, _Symbol, entry, stop, target, "Momentum demo 2.00")
                   : trade.Sell(volume, _Symbol, entry, stop, target, "Momentum demo 2.00");
   uint result = trade.ResultRetcode();
   bool accepted = sent && (result == TRADE_RETCODE_DONE ||
                           result == TRADE_RETCODE_DONE_PARTIAL ||
                           result == TRADE_RETCODE_PLACED);
   PrintFormat("Entry attempt: sent=%s retcode=%u (%s), volume=%.8f, estimated risk=%.2f %s",
               sent ? "true" : "false", result, trade.ResultRetcodeDescription(), volume,
               finalRisk, AccountInfoString(ACCOUNT_CURRENCY));
   Status(accepted ? "Order request accepted; inspect the Trade tab and execution report" :
                     "Order rejected/failed; no immediate retry; see Experts log");
}

void OnDeinit(const int reason)
{
   if(hFast != INVALID_HANDLE) IndicatorRelease(hFast);
   if(hSlow != INVALID_HANDLE) IndicatorRelease(hSlow);
   if(hAnchor != INVALID_HANDLE) IndicatorRelease(hAnchor);
   if(instanceFile!=INVALID_HANDLE) FileClose(instanceFile);
   Comment("");
}
