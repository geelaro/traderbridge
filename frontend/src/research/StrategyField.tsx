import { useApiResource } from "../api";
import type { ConfigurationResponse } from "../types";

export const defaultStrategy = "weekly_macd_kdj";

export default function StrategyField({refreshKey}:{refreshKey:number}) {
  const config = useApiResource<ConfigurationResponse>("/api/v1/config",refreshKey);
  const names = new Set([defaultStrategy,...(config.data?.strategy_names ?? [])]);
  return <label>策略
    <select name="strategy" defaultValue={defaultStrategy}>
      {[...names].map(name=><option key={name}>{name}</option>)}
    </select>
    {config.error && <small role="alert">策略列表加载失败，仅提供默认策略</small>}
  </label>;
}
