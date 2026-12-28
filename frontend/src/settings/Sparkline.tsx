import { signedTone } from "../format";
import "./sparkline.css";

export default function Sparkline({series}: {series?:[string,number][]}) {
  if (!series?.length) return <small>暂无缓存</small>;
  const [lastDay, last] = series[series.length-1];
  if (series.length < 2) return <small>样本不足 · {lastDay}</small>;
  const prices = series.map(([,price])=>price);
  const low = Math.min(...prices);
  const range = Math.max(...prices)-low;
  const points = prices.map((value,i)=>{
    const y = range ? 26 - 22 * ((value-low)/range) : 15;
    return [2+106*i/(series.length-1),y];
  });
  const label = `${series[0][0]} 至 ${lastDay}，${series.length} 根收盘价，${prices[0]} → ${last}`;
  return <div className={"price-spark tone-text-"+signedTone(last-prices[0])} title={label}>
    <svg viewBox="0 0 110 30" role="img" aria-label={label}>
      <path d={`M2 ${points[0][1]} H108`} stroke="var(--line)" strokeDasharray="3 3"/>
      <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"/>
      <circle cx="108" cy={points[points.length-1][1]} r="2" fill="currentColor"/>
    </svg>
    <small>截至 {lastDay}</small>
  </div>;
}
