// Read-only MT5 connection/specification snapshot, program version 1.00.
// No orders, account identifiers, credentials, permission changes or file writes.
// Attach to the intended symbol. Output appears in the Experts/Journal log.
// Compilation evidence is in evidence/. Connected-account validation is pending.
#property strict
#property version "1.00"
#property description "Read-only connection and contract checks; no trading actions."

bool ValidPositive(const double value)
{
   return MathIsValidNumber(value) && value > 0.0;
}

void OnStart()
{
   Print("CHECK_VERSION=1.00");
   Print("MODE=READ_ONLY;TRADE_ACTIONS=NONE");
   const bool connected = (bool)TerminalInfoInteger(TERMINAL_CONNECTED);
   PrintFormat("TERMINAL_CONNECTED=%s", connected ? "true" : "false");
   const string server = AccountInfoString(ACCOUNT_SERVER);
   const string currency = AccountInfoString(ACCOUNT_CURRENCY);
   if(!connected || server == "" || currency == "")
   {
      Print("CHECK_STATUS=UNAVAILABLE;REASON=NO_VERIFIED_CONNECTED_ACCOUNT");
      return;
   }
   const ENUM_ACCOUNT_TRADE_MODE mode =
      (ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   const ENUM_ACCOUNT_MARGIN_MODE marginMode =
      (ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   Print("SERVER=", server);
   Print("ACCOUNT_CURRENCY=", currency);
   Print("ACCOUNT_MODE=", EnumToString(mode));
   Print("ACCOUNT_MARGIN_MODE=", EnumToString(marginMode));
   PrintFormat("TERMINAL_ALGO_PERMISSION=%s",
      TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ? "true" : "false");
   PrintFormat("ACCOUNT_TRADE_PERMISSION=%s",
      AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) ? "true" : "false");
   PrintFormat("ACCOUNT_EA_PERMISSION=%s",
      AccountInfoInteger(ACCOUNT_TRADE_EXPERT) ? "true" : "false");
   PrintFormat("CURRENT_PROGRAM_TRADE_PERMISSION=%s",
      MQLInfoInteger(MQL_TRADE_ALLOWED) ? "true" : "false");
   Print("SYMBOL=", _Symbol);

   long digits, stops, freeze, tradeMode;
   double point, tickSize, contractSize, minLot, maxLot, lotStep;
   string profitCurrency;
   ResetLastError();
   const bool ok =
      SymbolInfoInteger(_Symbol, SYMBOL_DIGITS, digits) &&
      SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL, stops) &&
      SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL, freeze) &&
      SymbolInfoInteger(_Symbol, SYMBOL_TRADE_MODE, tradeMode) &&
      SymbolInfoDouble(_Symbol, SYMBOL_POINT, point) &&
      SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tickSize) &&
      SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE, contractSize) &&
      SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN, minLot) &&
      SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX, maxLot) &&
      SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP, lotStep) &&
      SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT, profitCurrency);
   if(!ok || digits < 0 || digits > 16 || stops < 0 || freeze < 0 ||
      !ValidPositive(point) || !ValidPositive(tickSize) ||
      !ValidPositive(contractSize) || !ValidPositive(minLot) ||
      !ValidPositive(maxLot) || maxLot < minLot ||
      !ValidPositive(lotStep) || profitCurrency == "")
   {
      PrintFormat("CHECK_STATUS=UNAVAILABLE;REASON=INVALID_SYMBOL_SPEC;ERROR=%d",
                  GetLastError());
      return;
   }
   PrintFormat("DIGITS=%I64d;POINT=%.12g;TICK_SIZE=%.12g", digits, point, tickSize);
   PrintFormat("CONTRACT_SIZE=%.12g;MIN_LOT=%.8f;MAX_LOT=%.8f;LOT_STEP=%.8f",
               contractSize, minLot, maxLot, lotStep);
   PrintFormat("STOPS_LEVEL_POINTS=%I64d;FREEZE_LEVEL_POINTS=%I64d", stops, freeze);
   Print("SYMBOL_TRADE_MODE=", EnumToString((ENUM_SYMBOL_TRADE_MODE)tradeMode));
   Print("PROFIT_CURRENCY=", profitCurrency);
   Print("ROUND_TRIP_COMMISSION=NOT_ESTIMATED;VERIFY_ACCOUNT_COST_SCHEDULE");
   Print("SWAP_AND_ADMIN_FEES=NOT_ESTIMATED;VERIFY_ACCOUNT_COST_SCHEDULE");

   MqlTick tick = {};
   const datetime serverNow = TimeTradeServer();
   if(!SymbolInfoTick(_Symbol, tick) || !ValidPositive(tick.bid) ||
      !ValidPositive(tick.ask) || tick.ask < tick.bid || tick.time <= 0)
   {
      Print("CHECK_STATUS=UNAVAILABLE;REASON=NO_VALID_QUOTE");
      return;
   }
   Print("QUOTE_SERVER_TIME=", TimeToString(tick.time, TIME_DATE | TIME_SECONDS));
   PrintFormat("BID=%.12g;ASK=%.12g;SPREAD_POINTS=%.3f",
               tick.bid, tick.ask, (tick.ask - tick.bid) / point);
   if(serverNow <= 0 || serverNow < tick.time)
   {
      Print("CHECK_STATUS=UNAVAILABLE;REASON=QUOTE_AGE_UNVERIFIED");
      return;
   }
   const long quoteAge = (long)(serverNow - tick.time);
   PrintFormat("QUOTE_AGE_SECONDS_ESTIMATE=%I64d", quoteAge);
   Print("QUOTE_CAUTION=SNAPSHOT_ONLY;AGE_USES_TERMINAL_SERVER_CLOCK_ESTIMATE");
   if(quoteAge > 60)
   {
      Print("CHECK_STATUS=UNAVAILABLE;REASON=STALE_QUOTE_OVER_60_SECONDS");
      return;
   }
   Print("CHECK_STATUS=SNAPSHOT_AVAILABLE;NOT_A_TRADING_OR_PROFITABILITY_APPROVAL");
}
