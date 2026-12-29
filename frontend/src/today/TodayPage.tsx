import { memo } from "react";
import type { Resource } from "../api";
import type { DecisionSummary, MarketState, PositionsResponse, SignalsResponse } from "../types";
import MarketSection from "./MarketSection";
import PositionsSection from "./PositionsSection";
import { ProximitySection, SignalsSection } from "./SignalsSection";
import SummaryBand from "./SummaryBand";

const Summary = memo(SummaryBand);
const Market = memo(MarketSection);
const Signals = memo(SignalsSection);
const Proximity = memo(ProximitySection);
const Positions = memo(PositionsSection);

export default function TodayPage({summary, market, signals, positions, refresh}: {
  summary: Resource<DecisionSummary>;
  market: Resource<MarketState>;
  signals: Resource<SignalsResponse>;
  positions: Resource<PositionsResponse>;
  refresh: () => void;
}) {
  return (
    <main className="main-content today-content">
      <h1 className="visually-hidden">今日</h1>
      <Summary data={summary.data} loading={summary.loading} error={summary.error} onRetry={refresh} />
      <Market data={market.data} loading={market.loading} error={market.error} onRetry={refresh} />
      <Signals data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
      <div className="watch-columns">
        <Proximity data={signals.data} loading={signals.loading} error={signals.error} onRetry={refresh} />
        <Positions data={positions.data} loading={positions.loading} error={positions.error} onRetry={refresh} />
      </div>
    </main>
  );
}
