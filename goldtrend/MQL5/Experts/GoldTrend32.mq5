// Private demo service. Locked to the requested account and XAUUSD M15.
// Dedicated DEMO account, one terminal, one EA instance. Never a real account.
// Closed M15 impulse with matching closed H1 EMA order. BUY ONLY. Stop 4 ATR(14), target 4R.
// Daily/peak limits stop NEW entries only: existing positions retain their SL/TP.
// Day reference = first observed equity of each broker-server day, not midnight.
// Deposits, withdrawals, other trading, deleted globals, or another terminal
// invalidate the risk-state assumptions. Persisted peak halt has no auto-reset.
// MaxEntriesPerDay limits reserved entry ATTEMPTS; failed attempts also count.
// Commission is account-currency cost per 1.0 lot, both sides combined.
// Slippage is an estimate, not a guarantee of execution or maximum loss.
#property strict
#property version "3.20"
#property description "Account-bound demo EA. No profitability claim."

#include <Trade/Trade.mqh>

input bool   EnableDemoOrders = false;  // Also requires active supervisor lease
const double RiskPercent = 0.08;        // Planned risk, including cost estimates
const double DailyLossPercent = 1.0;    // Stop new entries until next server day
const double PeakDrawdownPercent = 5.0; // Latched; no automatic reset
const int    MaxEntriesPerDay = 3;
const int    MaxSpreadPoints = 50;      // XAUUSD two decimals, maximum 0.50 USD/oz spread
const uint   SlippageBufferPoints = 20; // Applied to entry AND stop-exit estimate
const double RoundTripCommissionPerLot = 20.0; // Example only; configure correctly
const ulong  MagicNumber = 2026122601;

const ENUM_TIMEFRAMES SIGNAL_TF = PERIOD_M15;
const int FAST_EMA = 20, SLOW_EMA = 50, ANCHOR_EMA = 200, ATR_PERIOD = 14;
const double STOP_ATR = 4.0, REWARD_RISK = 4.0;

CTrade trade;
int hFast = INVALID_HANDLE, hSlow = INVALID_HANDLE, hAnchor = INVALID_HANDLE;
int h1Fast=INVALID_HANDLE,h1Slow=INVALID_HANDLE,h1Anchor=INVALID_HANDLE;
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

bool GoldContract()
{
   return _Symbol=="XAUUSD" && _Period==PERIOD_M15 && _Digits==2 &&
          SymbolInfoString(_Symbol,SYMBOL_CURRENCY_BASE)=="XAU" &&
          SymbolInfoString(_Symbol,SYMBOL_CURRENCY_PROFIT)=="USD" &&
          MathAbs(SymbolInfoDouble(_Symbol,SYMBOL_POINT)-0.01)<1e-9 &&
          MathAbs(SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE)-0.01)<1e-9 &&
          MathAbs(SymbolInfoDouble(_Symbol,SYMBOL_TRADE_CONTRACT_SIZE)-100.0)<1e-8 &&
          MathAbs(SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN)-0.01)<1e-9 &&
          MathAbs(SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP)-0.01)<1e-9;
}
bool CanPlaceGold()
{
   long flags=SymbolInfoInteger(_Symbol,SYMBOL_ORDER_MODE);
   return GoldContract() && SymbolInfoInteger(_Symbol,SYMBOL_TRADE_MODE)==SYMBOL_TRADE_MODE_FULL &&
      (flags & SYMBOL_ORDER_MARKET)!=0 && (flags & SYMBOL_ORDER_SL)!=0 && (flags & SYMBOL_ORDER_TP)!=0;
}
// Source template. Both constants must be bound privately to one demo account.
const long BoundDemoLogin=0;
const string BoundDemoServer="";
bool EnvironmentAllowed()
{
   if(BoundDemoLogin<=0 || StringLen(BoundDemoServer)==0)return false;
   return !MQLInfoInteger(MQL_TESTER) && TerminalInfoInteger(TERMINAL_CONNECTED) &&
          _Symbol=="XAUUSD" && _Period==PERIOD_M15 && _Digits==2 &&
          AccountInfoInteger(ACCOUNT_LOGIN)==BoundDemoLogin &&
          AccountInfoString(ACCOUNT_SERVER)==BoundDemoServer &&
          AccountInfoString(ACCOUNT_CURRENCY)=="USD" &&
          AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO;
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
   Comment("XAUUSD MOMENTUM 3.20\n", text,
           "\nM15 + H1 EMA20/50/200 | ATR14 | research only",
           "\nTotal attempts today: ", UsedToday(), "/", MaxEntriesPerDay,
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
         !MathIsValidNumber(n) || n != MathFloor(n) || n < 0 || n > MaxEntriesPerDay ||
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
   // On first attachment, wait for the next M15 bar rather than act mid-bar.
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

// Risk fractions track the existing account peak. These stages only reduce exposure.
double RiskFraction(const double equity,const double high)
{
   if(equity<=0 || high<=0 || equity<=0.95*high)return 0.0;
   if(equity<=0.965*high)return 0.0001;
   if(equity<=0.98*high)return 0.0003;
   return 0.0008;
}
// Cap the planned loss by the remaining headroom as well as fractional risk.
double RemainingRisk(const double equity,const double high,const double day)
{
   if(!Positive(equity) || !Positive(high) || !Positive(day))return 0.0;
   double risk=equity*MathMin(RiskFraction(equity,high),RiskPercent/100.0);
   return MathMax(0.0,MathMin(risk,MathMin(equity-day*(1.0-DailyLossPercent/100.0),
                                           equity-high*(1.0-PeakDrawdownPercent/100.0))));
}
double ActualBudget()
{
   const double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   if(!Positive(equity) || !Positive(peakEquity))return 0.0;
   return RemainingRisk(equity,peakEquity,dayEquity);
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
   double budget = ActualBudget();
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
   // No short entries in the selected version.
   return 0;
}

bool HigherReady()
{
   return SeriesInfoInteger(_Symbol,PERIOD_H1,SERIES_SYNCHRONIZED) &&
          BarsCalculated(h1Fast)>=221 && BarsCalculated(h1Slow)>=221 && BarsCalculated(h1Anchor)>=221;
}
int Confirm(const int signal,const double fast,const double slow,const double anchor)
{
   if(signal==1 && fast>slow && slow>anchor)return 1;
   // Shorts are disabled even if a sell signal reaches this function.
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
   if(direction!=0)
   {
      const datetime hour=bar-(bar%3600);
      if(!HigherReady() || iTime(_Symbol,PERIOD_H1,0)!=hour ||
         iTime(_Symbol,PERIOD_H1,1)!=hour-3600)return false;
      double a,b,c;
      if(!IndicatorValue(h1Fast,1,a) || !IndicatorValue(h1Slow,1,b) ||
         !IndicatorValue(h1Anchor,1,c) || iTime(_Symbol,PERIOD_H1,0)!=hour)return false;
      direction=Confirm(direction,a,b,c);
   }
   return true;
}

int InitializeStrategy()
{
   tester = (bool)MQLInfoInteger(MQL_TESTER);
   if(!EnvironmentAllowed())
   {
      Print("Blocked: requested XAUUSD demo account required.");
      return INIT_FAILED;
   }
   if(SymbolInfoString(_Symbol,SYMBOL_CURRENCY_BASE)!="XAU" ||
      SymbolInfoString(_Symbol,SYMBOL_CURRENCY_PROFIT)!="USD" ||
      AccountInfoString(ACCOUNT_CURRENCY)!="USD" || _Digits!=2)
   {
      Print("Requires two-decimal XAUUSD and a USD demo/tester account.");
      return INIT_FAILED;
   }
   if(!Positive(RiskPercent) || RiskPercent > 0.08 ||
      !Positive(DailyLossPercent) || DailyLossPercent > 1.0 ||
      !Positive(PeakDrawdownPercent) || PeakDrawdownPercent > 5.0 ||
      RiskPercent >= DailyLossPercent || DailyLossPercent >= PeakDrawdownPercent ||
      MaxEntriesPerDay != 3 || MaxSpreadPoints < 1 ||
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
   h1Fast=iMA(_Symbol,PERIOD_H1,FAST_EMA,0,MODE_EMA,PRICE_CLOSE);
   h1Slow=iMA(_Symbol,PERIOD_H1,SLOW_EMA,0,MODE_EMA,PRICE_CLOSE);
   h1Anchor=iMA(_Symbol,PERIOD_H1,ANCHOR_EMA,0,MODE_EMA,PRICE_CLOSE);
   if(h1Fast==INVALID_HANDLE || h1Slow==INVALID_HANDLE || h1Anchor==INVALID_HANDLE)return INIT_FAILED;
   hFast = iMA(_Symbol, SIGNAL_TF, FAST_EMA, 0, MODE_EMA, PRICE_CLOSE);
   hSlow = iMA(_Symbol, SIGNAL_TF, SLOW_EMA, 0, MODE_EMA, PRICE_CLOSE);
   hAnchor = iMA(_Symbol, SIGNAL_TF, ANCHOR_EMA, 0, MODE_EMA, PRICE_CLOSE);
   if(hFast == INVALID_HANDLE || hSlow == INVALID_HANDLE || hAnchor == INVALID_HANDLE)
      return INIT_FAILED;
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(SlippageBufferPoints);
   trade.SetAsyncMode(false);
   if(!trade.SetTypeFillingBySymbol(_Symbol)) return INIT_FAILED;
   if(FileIsExist("baseline.lock") && !GlobalVariableCheck(prefix + ".valid"))
      return INIT_FAILED;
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
   int marker=FileOpen("baseline.lock",FILE_BIN|FILE_READ|FILE_WRITE);
   if(marker==INVALID_HANDLE) return INIT_FAILED;
   FileClose(marker);
   Status("Account-bound DEMO, awaiting service permission");
   return INIT_SUCCEEDED;
}

bool ready=false, fault=false;
ulong lastTickMs=0;
bool QuoteRecent()
{
   const ulong now=GetTickCount64();
   return lastTickMs>0 && now>=lastTickMs && now-lastTickMs<=10000;
}
bool Permissions()
{
   return TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) && MQLInfoInteger(MQL_TRADE_ALLOWED) &&
          AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) && AccountInfoInteger(ACCOUNT_TRADE_EXPERT);
}
bool Lease()
{
   if(FileIsExist("STOP")) return false;
   int fd=FileOpen("trend32-permit.txt",FILE_READ|FILE_TXT|FILE_ANSI|FILE_SHARE_READ);
   if(fd==INVALID_HANDLE) return false;
   long until=StringToInteger(FileReadString(fd));
   FileClose(fd);
   long now=(long)TimeGMT();
   return now>0 && until>now && until<=now+16;
}
bool Authorized()
{
   return QuoteRecent() && PaperFlat() && ready && !fault && stateOK && EnableDemoOrders && EnvironmentAllowed() &&
          SameAccount() && CanPlaceGold() && Permissions() && Lease();
}

// Isolated virtual forward test when the broker disallows Expert Advisor orders.
// Paper observations use a separate ledger and share only entry gates and attempt limits.
// P&L in USD: XAUUSD 100 oz/lot. Bid/ask already account for spread.
// $0.05/oz adverse slippage per side plus $20 round trip per lot. Swap excluded.
const string SIM_LOG="GoldV3-PAPER.csv";
bool paperReady=false;
int paperSide=0, paperEntryDay=0, paperClosed=0;
double paperLots=0, paperFill=0, paperSL=0, paperTP=0, paperUSD=0;
double paperBase=0, paperHigh=0;
long paperId=0;
int paperCount=0, simRealizedDay=0;
double simRealizedToday=0;
ulong ledgerBytes=0;
bool LedgerPresent()
{
   if(!FileIsExist(SIM_LOG) || ledgerBytes==0)return false;
   int fd=FileOpen(SIM_LOG,FILE_READ|FILE_BIN|FILE_SHARE_READ);
   if(fd==INVALID_HANDLE)return false;
   bool ok=(FileSize(fd)==ledgerBytes);
   FileClose(fd);
   return ok;
}
bool PaperFlat(){return paperReady && paperSide==0 && LedgerPresent();}
int SimToday(){return (paperEntryDay==ServerDay())?paperCount:0;}
int UsedToday(){return (stateDay==ServerDay()?entries:0)+SimToday();}
bool CanReserve()
{
   return PaperFlat() && stateDay==ServerDay() && stateDay>0 && paperEntryDay<=stateDay &&
          entries>=0 && SimToday()>=0 && UsedToday()<MaxEntriesPerDay;
}
int EventDay(const datetime ts)
{
   MqlDateTime dt;
   if(ts<=0 || !TimeToStruct(ts,dt))return 0;
   return dt.year*10000+dt.mon*100+dt.day;
}
void SimRealized(const int day,const double pnl)
{
   if(day!=simRealizedDay){simRealizedDay=day;simRealizedToday=0;}
   simRealizedToday+=pnl;
}

bool PaperRecord(const string reason, const double px, const double net)
{
   if(paperId>0 && !LedgerPresent())return false;
   if(paperId==0 && (reason!="PAPER_START" || FileIsExist(SIM_LOG)))return false;
   int fd=FileOpen(SIM_LOG,FILE_READ|FILE_WRITE|FILE_ANSI|FILE_TXT|FILE_SHARE_READ);
   if(fd==INVALID_HANDLE) return false;
   bool ok=(FileSize(fd)==ledgerBytes && FileSeek(fd,0,SEEK_END));
   if(ok)
   {
      string row=StringFormat("%I64d,%I64d,%s,%.2f,%.2f,%d,%d,%.2f,%.2f,%.2f,%.2f,%.2f,%d,%.2f,%.2f",
         paperId+1,(long)TimeCurrent(),reason,px,net,paperSide,paperEntryDay,paperLots,paperFill,
         paperSL,paperTP,paperUSD,paperClosed,paperBase,paperHigh);
      string line=row+"\r\n";
      ok=(FileWriteString(fd,line)==(uint)StringLen(line));
      FileFlush(fd);
      if(FileSize(fd)!=ledgerBytes+(ulong)StringLen(line))ok=false;
      if(ok)ledgerBytes=FileSize(fd);
   }
   FileClose(fd);
   if(ok)++paperId;
   return ok;
}
bool ValidFields(const string &x[])
{
   for(int i=0;i<15;i++)
   {
      if(i==2)continue;
      if(i==0 || i==1 || i==5 || i==6 || i==12)
      {
         if(x[i]!=IntegerToString(StringToInteger(x[i])))return false;
      }
      else
      {
         double v=StringToDouble(x[i]);
         if(!MathIsValidNumber(v) || DoubleToString(v,2)!=x[i])return false;
      }
   }
   return true;
}
bool PaperRestore()
{
   ledgerBytes=0;paperId=0;paperCount=0;simRealizedDay=0;simRealizedToday=0;
   paperSide=0;paperEntryDay=0;paperClosed=0;
   paperLots=0;paperFill=0;paperSL=0;paperTP=0;paperUSD=0;
   paperBase=AccountInfoDouble(ACCOUNT_EQUITY);paperHigh=paperBase;
   if(!Positive(paperBase))return false;
   if(!FileIsExist(SIM_LOG))return false; // Keep the existing ledger on upgrade.
   int f=FileOpen(SIM_LOG,FILE_READ|FILE_TXT|FILE_ANSI|FILE_SHARE_READ);
   if(f==INVALID_HANDLE)return false;
   bool ok=true;
   datetime lastEvent=0;
   while(!FileIsEnding(f))
   {
      string row=FileReadString(f);
      if(row=="" && FileIsEnding(f))break;
      string col[];
      if(StringSplit(row,',',col)!=15 || !ValidFields(col) || StringToInteger(col[0])!=paperId+1 ||
         StringFind(col[2],"PAPER_")!=0){ok=false;break;}
      datetime ts=(datetime)StringToInteger(col[1]);
      int eday=EventDay(ts),entryDay=(int)StringToInteger(col[6]);
      int sd=(int)StringToInteger(col[5]);
      if(ts<lastEvent || eday<=0 || eday>ServerDay() || entryDay>eday){ok=false;break;}
      lastEvent=ts;
      double net=StringToDouble(col[4]),total=StringToDouble(col[11]);
      double base=StringToDouble(col[13]),high=StringToDouble(col[14]);
      double lots=StringToDouble(col[7]),fill=StringToDouble(col[8]);
      double stop=StringToDouble(col[9]),target=StringToDouble(col[10]);
      long closed=StringToInteger(col[12]);
      bool closing=(paperSide!=0 && sd==0);
      if(!Positive(base) || high<base || (paperId!=0 && base!=paperBase) ||
         closed!=paperClosed+(closing?1:0) || MathAbs(total-paperUSD-net)>0.001 ||
         (!closing && net!=0) || MathAbs(high-MathMax(paperId==0?base:paperHigh,base+total))>0.001)
      {ok=false;break;}
      if(sd!=0 && (!Positive(lots) || !Positive(fill) || !Positive(stop) || !Positive(target) ||
                   sd*(fill-stop)<=0 || sd*(target-fill)<=0)){ok=false;break;}
      if(closing)
      {
         double px=StringToDouble(col[3]);
         double expected=NormalizeDouble((paperSide*(px-paperFill)*100.0-RoundTripCommissionPerLot)*paperLots,2);
         if(!Positive(px) || MathAbs(expected-net)>0.011 || paperLots!=lots ||
            paperFill!=fill || paperSL!=stop || paperTP!=target){ok=false;break;}
      }
      if(col[2]=="PAPER_START")
      {
         if(paperId!=0 || entryDay!=0 || sd!=0){ok=false;break;}
      }
      else if(col[2]=="PAPER_BUY" || col[2]=="PAPER_SELL")
      {
         if(paperId<1 || entryDay!=eday || entryDay<paperEntryDay || paperSide!=0 ||
            sd!=(col[2]=="PAPER_BUY"?1:-1)){ok=false;break;}
         paperCount=entryDay==paperEntryDay?paperCount+1:1;
         if(paperCount>MaxEntriesPerDay){ok=false;break;}
      }
      else if(col[2]=="PAPER_TP" || col[2]=="PAPER_SL" || col[2]=="PAPER_END")
      {
         if(paperSide==0 || sd!=0 || entryDay!=paperEntryDay){ok=false;break;}
         SimRealized(eday,StringToDouble(col[4]));
      }
      else {ok=false;break;}
      ++paperId;
      paperSide=(int)StringToInteger(col[5]);
      paperEntryDay=(int)StringToInteger(col[6]);
      paperLots=StringToDouble(col[7]); paperFill=StringToDouble(col[8]);
      paperSL=StringToDouble(col[9]); paperTP=StringToDouble(col[10]);
      paperUSD=StringToDouble(col[11]); paperClosed=(int)StringToInteger(col[12]);
      paperBase=StringToDouble(col[13]);paperHigh=StringToDouble(col[14]);
   }
   ledgerBytes=FileSize(f);
   FileClose(f);
   if(!ok || !LedgerPresent() || UsedToday()>MaxEntriesPerDay || paperId<1 || !Positive(paperBase) || paperHigh<paperBase || paperClosed<0 ||
      !MathIsValidNumber(paperUSD) || paperSide< -1 || paperSide>1)return false;
   if(paperSide!=0 && (!Positive(paperLots) || !Positive(paperFill) ||
      !Positive(paperSL) || !Positive(paperTP) || paperEntryDay<=0))return false;
   return true;
}
void PaperExit()
{
   if(!paperReady || paperSide==0 || !EnvironmentAllowed() || !SameAccount() || !GoldContract())return;
   MqlTick q;
   if(!SymbolInfoTick(_Symbol,q) || !Positive(q.bid) || q.ask<q.bid ||
      q.time<=0 || TimeCurrent()-q.time>10)return;
   double quote=paperSide>0?q.bid:q.ask;
   bool sl=paperSide*(quote-paperSL)<=0;
   bool tp=paperSide*(quote-paperTP)>=0;
   bool enabled=(bool)AccountInfoInteger(ACCOUNT_TRADE_EXPERT);
   if(!sl && !tp && !enabled)return;
   double px=(tp?paperTP:quote)-paperSide*0.05;
   double pnl=NormalizeDouble((paperSide*(px-paperFill)*100.0-RoundTripCommissionPerLot)*paperLots,2);
   if(!MathIsValidNumber(pnl)){paperReady=false;return;}
   SimRealized(ServerDay(),pnl);
   paperUSD+=pnl;
   paperHigh=MathMax(paperHigh,paperBase+paperUSD);
   ++paperClosed;paperSide=0;
   paperReady=PaperRecord(sl?"PAPER_SL":(tp?"PAPER_TP":"PAPER_END"),px,pnl);
}
void PaperEnter(const bool buy,const double maxLots,const double px,const double stop,const double tp)
{
   if(!buy || !CanReserve() || !CanPlaceGold() ||
      AccountInfoInteger(ACCOUNT_TRADE_EXPERT) || !EnvironmentAllowed() || !SameAccount() ||
      !stateOK || fault || !ready || peakHalt || dailyHalt || FileIsExist("STOP") ||
      PositionsTotal()!=0 || OrdersTotal()!=0)return;
   double eq=paperBase+paperUSD;
   double todayRef=eq-(simRealizedDay==ServerDay()?simRealizedToday:0.0);
   double budget=RemainingRisk(eq,paperHigh,todayRef);
   double risk=MathAbs(px-stop)*100.0+2.0*SlippageBufferPoints*_Point*100.0+RoundTripCommissionPerLot;
   if(!Positive(risk) || !Positive(budget))return;
   double lots=NormalizeDouble(MathFloor(MathMin(maxLots,budget/risk)*100.0+1e-9)*0.01,2);
   if(lots<0.01 || lots>maxLots || risk*lots>budget+1e-8)return;
   paperLots=lots;
   paperCount=SimToday()+1;
   paperSide=buy?1:-1;paperEntryDay=ServerDay();
   paperFill=NormalizeDouble(px+paperSide*0.05,2);
   paperSL=stop;paperTP=tp;
   paperReady=PaperRecord(buy?"PAPER_BUY":"PAPER_SELL",paperFill,0);
}
int OnInit()
{
   if(MQLInfoInteger(MQL_TESTER) || _Symbol!="XAUUSD" || _Period!=PERIOD_M15)
      return INIT_FAILED;
   ready=false;lastTickMs=0;
   fault=false;
   paperReady=false;
   return EventSetTimer(5) ? INIT_SUCCEEDED : INIT_FAILED;
}

void OnTimer()
{
   if(FileIsExist("shutdown.flag")) { TerminalClose(0); return; }
   bool connected=(bool)TerminalInfoInteger(TERMINAL_CONNECTED);
   bool match=EnvironmentAllowed();
   if(connected && AccountInfoInteger(ACCOUNT_LOGIN)!=0 && AccountInfoString(ACCOUNT_CURRENCY)!="" && !match)
      fault=true;
   if(!fault && match && !ready && TimeCurrent()>0 && Positive(AccountInfoDouble(ACCOUNT_EQUITY))
      && SymbolIsSynchronized(_Symbol) && iTime(_Symbol,SIGNAL_TF,0)>0)
   {
      ready=GoldContract() && (InitializeStrategy()==INIT_SUCCEEDED);
      if(!ready) fault=true;
      else paperReady=PaperRestore();
   }
   if(ready && match && !fault && !UpdateRiskState()) fault=true;
   if(ready && paperReady && !LedgerPresent())paperReady=false;
   int bars=ready ? BarsCalculated(hAnchor) : -1;
   int f=FileOpen("trend32-health.txt",FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_SHARE_READ);
   if(f==INVALID_HANDLE) return;
   string report=StringFormat("utc=%I64d connected=%d match=%d demo=%d account=%d expert=%d terminal=%d mql=%d",
      (long)TimeGMT(),(int)connected,(int)match,(int)(AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO),
      (int)AccountInfoInteger(ACCOUNT_TRADE_ALLOWED),(int)AccountInfoInteger(ACCOUNT_TRADE_EXPERT),
      (int)TerminalInfoInteger(TERMINAL_TRADE_ALLOWED),(int)MQLInfoInteger(MQL_TRADE_ALLOWED));
   report+=StringFormat(" input=%d initialized=%d fault=%d risk=%d daily=%d peak=%d armed=%d bars=%d",
      (int)EnableDemoOrders,(int)ready,(int)fault,(int)stateOK,(int)dailyHalt,(int)peakHalt,(int)Authorized(),bars);
   report+=StringFormat(" attempts=%d positions=%d pending=%d day=%d time=%I64d sync=%d",
      entries,PositionsTotal(),OrdersTotal(),stateDay,(long)TimeCurrent(),(int)SymbolIsSynchronized(_Symbol));
   report+=StringFormat(" gold=%d contract=%d market=%d spread=%d",
      (int)(_Symbol=="XAUUSD" && _Period==PERIOD_M15),(int)GoldContract(),
      (int)CanPlaceGold(),(int)SymbolInfoInteger(_Symbol,SYMBOL_SPREAD));
   report+=StringFormat(" active32=1 riskbp=%d simok=%d simopen=%d simclosed=%d simcents=%I64d",
      (int)MathRound(10000.0*RiskFraction(AccountInfoDouble(ACCOUNT_EQUITY),peakEquity)),
      (int)paperReady,(int)(paperSide!=0),paperClosed,(long)MathRound(paperUSD*100.0));
   report+=StringFormat(" cap=%d simtoday=%d used=%d h1=%d",MaxEntriesPerDay,SimToday(),UsedToday(),(int)(ready && HigherReady()));
   report+=StringFormat(" fresh=%d",(int)QuoteRecent());
   FileWriteString(f,report+"\r\n");
   FileFlush(f);
   FileClose(f);
}

void OnTick()
{
   if(!ready || fault) return;
   if(!EnvironmentAllowed() || !SameAccount())
   {
      Status("Account not permitted or changed: entry blocked; reattach on the intended demo.");
      return;
   }
   lastTickMs=GetTickCount64();
   bool occupied=(paperSide!=0);
   PaperExit();
   if(!UpdateRiskState()) { fault=true; Status("Risk state unavailable: entry blocked"); return; }
   if(dailyHalt || peakHalt) Status("Equity limit active: new entries blocked");
   if(BarsCalculated(hFast)<221 || BarsCalculated(hSlow)<221 || BarsCalculated(hAnchor)<221)
   { Status("Waiting for indicator history"); return; }
   datetime bar = iTime(_Symbol, SIGNAL_TF, 0);
   if(bar <= 0 || bar <= lastBar) return;
   if(lastBar == 0)
   {
      lastBar = bar;
      if(!Commit()) Status("Unable to persist initial bar: entry blocked");
      else Status("Initial history ready: waiting for the next M15 bar");
      return;
   }
   double atr=0.0;
   int direction=0;
   if(!ClosedSignal(bar,direction,atr))
   { Status("Closed-bar indicator data unavailable"); return; }
   lastBar = bar;
   if(!Commit()) { Status("Unable to persist bar: entry blocked"); return; }
   // Consume each ready bar even when entry is blocked: closing a position
   // mid-bar must not trigger a late entry from an already observed crossover.
   if(dailyHalt || peakHalt) { Status("Equity limit active: new entries blocked"); return; }
   if(occupied) { Status("Position at candle open: skip"); return; }
   if(!CanReserve()) { Status("Daily entry-attempt limit reached"); return; }
   if(PositionsTotal() != 0 || OrdersTotal() != 0)
   { Status("Account has a position/order: no additional entry"); return; }
   if(direction!=1) { Status("Waiting for M15 and H1 upward trend, impulse and session"); return; }
   bool buy=direction>0;
   if(TimeCurrent()<bar || TimeCurrent()-bar>=60)
   { Status("Late first tick: skip this candle"); return; }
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
   if(!AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
   {
      PaperEnter(buy,volume,entry,stop,target);
      Status("Broker EA permission off. Paper observations only.");
      return;
   }
   // Recheck the account and restrictions immediately before any order request.
   if(!Authorized() ||
      (!tester && (!MQLInfoInteger(MQL_TRADE_ALLOWED) || !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ||
                   !AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))) ||
      PositionsTotal() != 0 || OrdersTotal() != 0 || !UpdateRiskState() ||
      dailyHalt || peakHalt || !CanReserve())
   { Status("Final entry check blocked the order"); return; }
   double finalBudget = ActualBudget();
   double finalRisk = PlannedLoss(side, volume, entry, stop, point);
   if(!Positive(finalBudget) || !Positive(finalRisk) || finalRisk > finalBudget)
   { Status("Final risk estimate exceeds budget"); return; }
   // Reserve BEFORE sending, so restart/failure cannot silently reset the count.
   ++entries;
   if(!Commit()) { Status("Unable to reserve entry attempt: blocked"); return; }
   if(!Authorized() || dailyHalt || peakHalt || UsedToday()>MaxEntriesPerDay)
   { Status("Immediate pre-send account check blocked the order"); return; }
   if(TimeCurrent()<bar || TimeCurrent()>=bar+60 || PositionsTotal()!=0 || OrdersTotal()!=0)
   { Status("Window or account state changed: skip"); return; }
   MqlTick fresh;
   if(!SymbolInfoTick(_Symbol,fresh) || fresh.time<bar || fresh.time>=bar+60 ||
      !Positive(fresh.bid) || fresh.ask<fresh.bid ||
      fresh.ask-fresh.bid > MaxSpreadPoints*point+1e-8 ||
      MathAbs(fresh.ask-entry)>SlippageBufferPoints*point+1e-8 ||
      !Authorized() || finalRisk>ActualBudget())return;
   // Include any adverse movement between sizing and the last quote.
   if(!buy || !Positive(fresh.ask) || fresh.ask<=stop || fresh.ask>=target ||
      fresh.bid-stop<minDistance || target-fresh.bid<minDistance)return;
   double atSend=PlannedLoss(ORDER_TYPE_BUY,volume,fresh.ask,stop,point);
   if(!Positive(atSend) || atSend>ActualBudget() || !Authorized() ||
      PositionsTotal()!=0 || OrdersTotal()!=0 || ServerDay()!=stateDay)return;
   bool sent = trade.Buy(volume, _Symbol, fresh.ask, stop, target, "Gold demo 3.20");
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
   EventKillTimer();
   if(h1Fast!=INVALID_HANDLE)IndicatorRelease(h1Fast);
   if(h1Slow!=INVALID_HANDLE)IndicatorRelease(h1Slow);
   if(h1Anchor!=INVALID_HANDLE)IndicatorRelease(h1Anchor);
   if(hFast != INVALID_HANDLE) IndicatorRelease(hFast);
   if(hSlow != INVALID_HANDLE) IndicatorRelease(hSlow);
   if(hAnchor != INVALID_HANDLE) IndicatorRelease(hAnchor);
   if(instanceFile!=INVALID_HANDLE) FileClose(instanceFile);
   Comment("");
}
