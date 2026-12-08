/** Unit-economics model for a consumer personal agent. All money in USD internally. */
export type EconInputs = {
  price: number; // USD / user / month
  users: number;
  tasks: number; // successful-task demand per user per month (attempts if retries off)
  success: number; // 0..1
  retryFailed: boolean; // failed tasks are retried until success (attempts = tasks / success)
  mixFast: number; mixDefault: number; mixDeep: number; // % shares
  tokIn: number; tokOut: number; // tokens per attempt
  fastIn: number; fastOut: number; defIn: number; defOut: number; deepIn: number; deepOut: number; // USD per M tokens
  cacheHit: number; // 0..1 share of input tokens served from cache
  cacheFactor: number; // cached-input price as share of normal input price
  infra: number; // USD / user / month
  telMin: number; telCost: number; // minutes / user / month, USD / min
  payFee: number; // % of price
  churn: number; // % / month
  cac: number; // USD
};

export const DEFAULTS: EconInputs = {
  price: 15, users: 10000, tasks: 60, success: 0.7, retryFailed: true,
  mixFast: 60, mixDefault: 30, mixDeep: 10, tokIn: 20000, tokOut: 1500,
  fastIn: 1, fastOut: 5, defIn: 3, defOut: 15, deepIn: 5, deepOut: 25,
  cacheHit: 0.5, cacheFactor: 0.1, infra: 0.5, telMin: 10, telCost: 0.03,
  payFee: 3.5, churn: 6, cac: 40,
};

export function compute(i: EconInputs) {
  const mixTot = i.mixFast + i.mixDefault + i.mixDeep || 1;
  const tier = (pin: number, pout: number) => (i.tokIn * (1 - i.cacheHit) * pin + i.tokIn * i.cacheHit * pin * i.cacheFactor + i.tokOut * pout) / 1e6;
  const costFast = tier(i.fastIn, i.fastOut), costDef = tier(i.defIn, i.defOut), costDeep = tier(i.deepIn, i.deepOut);
  const costPerTask = (i.mixFast * costFast + i.mixDefault * costDef + i.mixDeep * costDeep) / mixTot;
  const success = Math.max(0.01, Math.min(1, i.success));
  const attempts = i.retryFailed ? i.tasks / success : i.tasks;
  const successful = i.retryFailed ? i.tasks : i.tasks * success;
  const costPerSuccess = costPerTask / success;
  const llm = attempts * costPerTask;
  const tel = i.telMin * i.telCost;
  const fees = (i.payFee / 100) * i.price;
  const cogs = llm + i.infra + tel + fees;
  const contribution = i.price - cogs;
  const margin = i.price > 0 ? contribution / i.price : 0;
  const churn = Math.max(0.001, i.churn / 100);
  const ltv = contribution / churn;
  const ltvCac = i.cac > 0 ? ltv / i.cac : Infinity;
  const payback = contribution > 0 ? i.cac / contribution : Infinity;
  return {
    costFast, costDef, costDeep, costPerTask, costPerSuccess, attempts, successful, llm, tel, fees, cogs, contribution, margin, ltv, ltvCac, payback,
    lifetimeMonths: 1 / churn,
    revenueTotal: i.price * i.users, grossProfitTotal: contribution * i.users, llmTotal: llm * i.users,
    breakEvenPrice: (llm + i.infra + tel) / (1 - i.payFee / 100),
  };
}
