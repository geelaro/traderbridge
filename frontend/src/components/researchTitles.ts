export const researchTitles = {
  "/research/catalog": "研究目录",
  "/research/briefings": "每日简报",
  "/research/evidence": "研究证据",
  "/research/coverage": "宏观与行业",
  "/research/studies": "策略档案与事件研究",
  "/research/r18": "样本外验证",
  "/research/company": "公司深研",
  "/research": "单标回测",
  "/research/portfolio": "组合回测",
  "/research/signals": "历史信号",
  "/research/forward": "信号有效性",
  "/research/analog": "历史相似行情",
  "/research/monte-carlo": "蒙特卡洛",
} as const;

export const decisionTitles = {
  "/research/opportunities": "机会池",
  "/research/execution": "交易执行",
} as const;

export const reviewTitles = {
  "/research/cards": "真实持仓复盘卡",
  "/research/reviews": "机会复盘",
  "/research/knowledge": "个人知识库",
  "/performance": "绩效分析",
  "/performance/decisions": "决策复盘",
  "/performance/operations": "运行记录",
  "/research/brinson": "Brinson 归因",
  "/research/factors": "因子归因",
} as const;

export function workspace(path: string) {
  if (path in decisionTitles) return {title:"决策", path:"/research/opportunities", tabs:decisionTitles};
  if (path in reviewTitles) return {title:"复盘", path:"/research/cards", tabs:reviewTitles};
  return {title:"研究", path:"/research/catalog", tabs:researchTitles};
}
