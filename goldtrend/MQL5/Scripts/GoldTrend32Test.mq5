#property strict
#property version "1.00"
int mockDay=20261214,stateDay=20261214,entries=0,mockPos=0,mockOrd=0;
datetime mockTime=D'2026.12.14 10:00';
bool mockPermission=false,mockStop=false;
bool stateOK=true,ready=true,fault=false,peakHalt=false,dailyHalt=false;
const double RoundTripCommissionPerLot=20;
const uint SlippageBufferPoints=20;
const int MaxEntriesPerDay=3;
bool CanPlaceGold(){return true;}
bool SameAccount(){return true;}
bool EnvironmentAllowed(){return true;}
bool GoldContract(){return true;}
bool Positive(double v){return v>0 && MathIsValidNumber(v);}
double mockBid=2000;
bool FakeQuote(MqlTick &q){q.bid=mockBid;q.ask=mockBid+0.27;q.time=mockTime;return true;}
const double RiskPercent=0.08,DailyLossPercent=1.0,PeakDrawdownPercent=5.0;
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

int Confirm(const int signal,const double fast,const double slow,const double anchor)
{
   if(signal==1 && fast>slow && slow>anchor)return 1;
   // Shorts are disabled even if a sell signal reaches this function.
   return 0;
}
const string SIM_LOG="Gold32-QA-only.csv";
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
int SimToday(){return (paperEntryDay==mockDay)?paperCount:0;}
int UsedToday(){return (stateDay==mockDay?entries:0)+SimToday();}
bool CanReserve()
{
   return PaperFlat() && stateDay==mockDay && stateDay>0 && paperEntryDay<=stateDay &&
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
         paperId+1,(long)mockTime,reason,px,net,paperSide,paperEntryDay,paperLots,paperFill,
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
   paperBase=10000.0;paperHigh=paperBase;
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
      if(ts<lastEvent || eday<=0 || eday>mockDay || entryDay>eday){ok=false;break;}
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
   if(!FakeQuote(q) || !Positive(q.bid) || q.ask<q.bid ||
      q.time<=0 || mockTime-q.time>10)return;
   double quote=paperSide>0?q.bid:q.ask;
   bool sl=paperSide*(quote-paperSL)<=0;
   bool tp=paperSide*(quote-paperTP)>=0;
   bool enabled=(bool)mockPermission;
   if(!sl && !tp && !enabled)return;
   double px=(tp?paperTP:quote)-paperSide*0.05;
   double pnl=NormalizeDouble((paperSide*(px-paperFill)*100.0-RoundTripCommissionPerLot)*paperLots,2);
   if(!MathIsValidNumber(pnl)){paperReady=false;return;}
   SimRealized(mockDay,pnl);
   paperUSD+=pnl;
   paperHigh=MathMax(paperHigh,paperBase+paperUSD);
   ++paperClosed;paperSide=0;
   paperReady=PaperRecord(sl?"PAPER_SL":(tp?"PAPER_TP":"PAPER_END"),px,pnl);
}
void PaperEnter(const bool buy,const double maxLots,const double px,const double stop,const double tp)
{
   if(!buy || !CanReserve() || !CanPlaceGold() ||
      mockPermission || !EnvironmentAllowed() || !SameAccount() ||
      !stateOK || fault || !ready || peakHalt || dailyHalt || mockStop ||
      mockPos!=0 || mockOrd!=0)return;
   double eq=paperBase+paperUSD;
   double todayRef=eq-(simRealizedDay==mockDay?simRealizedToday:0.0);
   double budget=RemainingRisk(eq,paperHigh,todayRef);
   double risk=MathAbs(px-stop)*100.0+2.0*SlippageBufferPoints*0.01*100.0+RoundTripCommissionPerLot;
   if(!Positive(risk) || !Positive(budget))return;
   double lots=NormalizeDouble(MathFloor(MathMin(maxLots,budget/risk)*100.0+1e-9)*0.01,2);
   if(lots<0.01 || lots>maxLots || risk*lots>budget+1e-8)return;
   paperLots=lots;
   paperCount=SimToday()+1;
   paperSide=buy?1:-1;paperEntryDay=mockDay;
   paperFill=NormalizeDouble(px+paperSide*0.05,2);
   paperSL=stop;paperTP=tp;
   paperReady=PaperRecord(buy?"PAPER_BUY":"PAPER_SELL",paperFill,0);
}
int checks=0, failed=0;
string results="";
void Check(bool ok){checks++;if(!ok){failed++;results+=" "+IntegerToString(checks);}}
void Buy(){PaperEnter(true,0.01,2000,1995,2015);}
void CloseWin(){mockBid=2016;PaperExit();mockBid=2000;mockTime+=900;}
// Supplemental history only. No account data or orders.
void ExportWindow(const string name,const ENUM_TIMEFRAMES tf,const datetime since,const datetime before)
{
   if(_Symbol!="XAUUSD" || FileIsExist(name))return;
   MqlRates bars[];
   int count=CopyRates(_Symbol,tf,since,before-1,bars);
   if(count<1)return;
   int fd=FileOpen(name,FILE_WRITE|FILE_ANSI|FILE_CSV,',');
   if(fd==INVALID_HANDLE)return;
   FileWrite(fd,"time","open","high","low","close","spread","ticks");
   for(int i=0;i<count && !IsStopped();i++)
   {
      if(bars[i].time<since || bars[i].time>=before)continue;
      FileWrite(fd,(long)bars[i].time,DoubleToString(bars[i].open,2),
         DoubleToString(bars[i].high,2),DoubleToString(bars[i].low,2),
         DoubleToString(bars[i].close,2),bars[i].spread,bars[i].tick_volume);
   }
   FileClose(fd);
}
void OnStart()
{
   if(FileIsExist(SIM_LOG))FileDelete(SIM_LOG);
   Check(RiskFraction(9900,10000)==0.0008);
   Check(RiskFraction(9800,10000)==0.0003);
   Check(RiskFraction(9650,10000)==0.0001);
   Check(RiskFraction(9500,10000)==0.0);
   Check(Confirm(1,3,2,1)==1 && Confirm(-1,1,2,3)==0);
   Check(Confirm(1,1,2,3)==0 && Confirm(-1,3,2,1)==0 && Confirm(1,3,2,2)==0);
   Check(!PaperRestore());
   Check(PaperRecord("PAPER_START",0,0));
   paperReady=PaperRestore();
   Check(paperReady && paperId==1 && CanReserve());
   mockPermission=true; Buy(); mockPermission=false;
   mockStop=true;Buy();mockStop=false;
   mockPos=1; Buy(); mockPos=0;
   mockOrd=1; Buy(); mockOrd=0;
   Check(paperSide==0 && UsedToday()==0);
   Buy();Buy();
   Check(paperSide==1 && paperLots==0.01 && paperId==2 && !CanReserve());
   Check(PaperRestore() && paperSide==1 && SimToday()==1 && !CanReserve());
   CloseWin();
   Check(paperSide==0 && paperClosed==1 && MathAbs(paperUSD-14.70)<0.001 && UsedToday()==1);
   Buy();CloseWin();
   Check(UsedToday()==2 && CanReserve());
   Check(PaperRestore() && UsedToday()==2 && CanReserve());
   Buy();CloseWin();
   Check(UsedToday()==3 && !CanReserve());
   Buy();
   Check(paperSide==0 && paperClosed==3 && SimToday()==3 && !CanReserve());
   Check(PaperRestore() && UsedToday()==3 && !CanReserve());
   mockDay++;mockTime+=86400;
   Check(!CanReserve());
   stateDay=mockDay;entries=0;
   Check(CanReserve() && SimToday()==0);
   entries=1;Buy();CloseWin();
   Check(SimToday()==1 && UsedToday()==2 && CanReserve());
   entries++;
   Check(!CanReserve() && UsedToday()==3 && PaperRestore());
   Buy(); Check(paperSide==0 && paperClosed==4);
   mockDay++;mockTime+=86400;stateDay=mockDay;entries=0;
   PaperEnter(false,0.01,2000,2005,1985);
   Check(paperSide==0 && UsedToday()==0);
   Buy();mockBid=1994;PaperExit();
   mockBid=2000;
   Check(paperSide==0 && paperClosed==5 && MathAbs(simRealizedToday+6.30)<0.001);
   Check(PaperRestore() && SimToday()==1 && MathAbs(simRealizedToday+6.30)<0.001);
   Buy();mockPermission=true;PaperExit();
   Check(paperSide==0 && SimToday()==2 && paperClosed==6 && CanReserve());
   Check(PaperRestore() && paperClosed==6 && paperSide==0);
   Check(MathAbs(RemainingRisk(9901,10000,10000)-1.0)<0.0001);
   Check(MathAbs(RemainingRisk(9500.5,10000,9500.5)-0.5)<0.0001);
   Check(RemainingRisk(9500,10000,9500)==0 && RemainingRisk(9900,10000,10000)==0);
   Check(RemainingRisk(10000,10000,10000)==8);
   Check(Direction(3,2,1,2000,2004,1999,2004,3,7,1)==1);
   Check(Direction(3,2,1,2000,2004,1999,2004,3,14,5)==0);
   Check(Direction(1,2,3,2004,2004,1999,1999,3,10,1)==0);
   Check(Direction(3,2,1,2000,2004,1999,2004,4,10,2)==0);
   Check(Direction(3,2,1,2000,2004,1999,2004,3,10,0)==0);
   Check(Direction(3,2,1,2000,2004,1999,2004,3,19,3)==0);
   Check(LedgerPresent());
   int bad=FileOpen(SIM_LOG,FILE_READ|FILE_WRITE|FILE_ANSI|FILE_TXT);
   if(bad!=INVALID_HANDLE){FileSeek(bad,0,SEEK_END);FileWriteString(bad,"x");FileClose(bad);}
   Check(!LedgerPresent() && !CanReserve() && !PaperRestore());
   FileDelete(SIM_LOG);
   Check(!PaperRecord("PAPER_BUY",2000,0) && !FileIsExist(SIM_LOG));
   ExportWindow("Gold32-before.csv",PERIOD_M15,D'2020.01.01',D'2021.10.01');
   ExportWindow("Gold32-after.csv",PERIOD_M5,D'2026.12.18 23:55',D'2026.12.25');
   int f=FileOpen("Gold32-QA-result.txt",FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(f!=INVALID_HANDLE){FileWriteString(f,StringFormat("tested=%d failed=%d",checks,failed)+results);FileClose(f);}
   FileDelete(SIM_LOG);
}
