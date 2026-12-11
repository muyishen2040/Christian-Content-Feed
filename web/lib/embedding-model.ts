export const BGE_MODEL = {
  name: "BAAI/bge-small-zh-v1.5",
  revision: "7999e1d3359715c523056ef9478215996d62a620",
  exportRevision: "fcecc3c5fef6becfa2b2bdda15c1c938857be534",
  dimension: 512,
} as const;

export const TESTIMONY_MODEL_VERSION =
  BGE_MODEL.revision + ":" + BGE_MODEL.exportRevision;
export const PREFERENCE_MODEL_VERSION =
  BGE_MODEL.name + "@" + BGE_MODEL.revision + "/" + BGE_MODEL.exportRevision;
