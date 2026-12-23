export const categories = {
  fact: ["客观事实","原始资料能直接验证什么？"],
  consensus: ["市场共识","谁在何时给出了什么一致预期？"],
  inference: ["研究推论","证据支持怎样的推断？"],
  judgment: ["主观判断","你个人如何权衡这些信息？"],
};
export const pools = { short: "短线", medium: "中期", core: "长期核心" };
export type Horizon = keyof typeof pools;
