// The canonical topic names and aliases come from pipeline/taxonomy.py.
const topics = [
  ["healing", "醫治與健康", "医治与健康"],
  ["family", "家庭與婚姻", "家庭与婚姻"],
  ["youth", "青少年與成長", "青少年与成长"],
  ["provision", "供應與工作", "供应与工作"],
  ["peace_anxiety", "平安與焦慮", "平安与焦虑"],
  ["grief_comfort", "安慰與失落", "安慰与失落"],
  ["forgiveness", "饒恕與和好", "饶恕与和好"],
  ["conversion", "信主與歸向", "信主与归向"],
  ["faith_trial", "信心與試煉", "信心与试炼"],
  ["prayer_guidance", "禱告與引導", "祷告与引导"],
  ["addiction_freedom", "釋放與勝過", "释放与胜过"],
  ["mission_service", "事奉與宣教", "事奉与宣教"],
  ["gratitude_grace", "感恩與恩典", "感恩与恩典"],
] as const;

const topicLabels = new Map<string, string>(
  topics.flatMap(([slug, traditional, simplified]) =>
    [slug, traditional, simplified].map(
      (value) => [value, traditional] as const,
    ),
  ),
);

export function storyTopicLabel(values: readonly string[]): string {
  for (const value of values) {
    const label = topicLabels.get(value.trim().toLowerCase());
    if (label) return label;
  }
  return "生命見證";
}
