import { Calculator, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { SavedViews } from "../components/Actions";
import { Chart } from "../components/Chart";
import { Button, Card, Input, PageHeader, Select, Stat } from "../components/ui";
import { compute, DEFAULTS, type EconInputs } from "./a/econ";
import { Table } from "./a/shared";

type Cur = "USD" | "PLN";
type State = { inputs: EconInputs; currency: Cur; fx: number };
type NumKey = { [K in keyof EconInputs]: EconInputs[K] extends number ? K : never }[keyof EconInputs];

export default function UnitEconomics() {
  const [inp, setInp] = useState<EconInputs>(DEFAULTS);
  const [cur, setCur] = useState<Cur>("USD");
  const [fx, setFx] = useState(4.0);
  const [sens, setSens] = useState<"price" | "success">("price");
  const r = useMemo(() => compute(inp), [inp]);
  const k = cur === "PLN" ? fx : 1;
  const money = (v: number, d = 2) => (isFinite(v) ? `${(v * k).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d })} ${cur === "PLN" ? "zł" : "$"}` : "∞");
  const set = (key: keyof EconInputs, v: number | boolean) => setInp({ ...inp, [key]: v });

  const ctx: Ctx = { inp, set, k, cur };

  const sensData = useMemo(() => {
    const xs = sens === "price" ? Array.from({ length: 31 }, (_, i) => +(inp.price * (0.25 + i * 0.075)).toFixed(2)) : Array.from({ length: 19 }, (_, i) => +(0.1 + i * 0.05).toFixed(2));
    return xs.map((x) => { const c = compute(sens === "price" ? { ...inp, price: x } : { ...inp, success: x }); return { x, margin: c.margin, cps: c.costPerSuccess, ltvCac: c.ltvCac }; });
  }, [inp, sens]);

  return (
    <div>
      <PageHeader icon={<Calculator size={18} />} title="Unit Economics"
        subtitle="Scenario simulator for a consumer personal agent. Every input is an editable assumption — nothing on this page is verified market data."
        actions={<>
          <SavedViews<State> workspace="economics" state={{ inputs: inp, currency: cur, fx }} onLoad={(s) => { if (s.inputs) setInp({ ...DEFAULTS, ...s.inputs }); if (s.currency) setCur(s.currency); if (s.fx) setFx(s.fx); }} />
          <Button size="sm" variant="ghost" onClick={() => setInp(DEFAULTS)}><RotateCcw size={12} />Defaults</Button>
        </>} />
      <div role="note" className="mb-4 rounded-lg border border-orange-500/40 bg-orange-500/10 px-3 py-2 text-[12.5px]">
        <b>Assumptions, not data.</b> Defaults are illustrative starting points (token prices are indicative list-price tiers, not quotes). Save scenarios to compare; validate with real usage telemetry and Evaluation Lab cost measurements.
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3 mb-4">
        <Stat label="Cost / task" value={money(r.costPerTask, 4)} hint="blended model mix, per attempt" />
        <Stat label="Cost / successful task" value={money(r.costPerSuccess, 4)} hint={`÷ ${(inp.success * 100).toFixed(0)}% success`} />
        <Stat label="Gross margin" value={`${(r.margin * 100).toFixed(1)}%`} tone={r.margin < 0 ? "bad" : r.margin < 0.5 ? "warn" : "good"} />
        <Stat label="Contribution / user" value={money(r.contribution)} hint="per month" tone={r.contribution < 0 ? "bad" : undefined} />
        <Stat label="LTV" value={money(r.ltv, 0)} hint={`${r.lifetimeMonths.toFixed(1)} mo avg lifetime`} tone={r.ltv < 0 ? "bad" : undefined} />
        <Stat label="LTV / CAC" value={isFinite(r.ltvCac) ? `${r.ltvCac.toFixed(2)}×` : "∞"} tone={r.ltvCac < 1 ? "bad" : r.ltvCac < 3 ? "warn" : "good"} hint="≥3× commonly targeted" />
        <Stat label="CAC payback" value={isFinite(r.payback) ? `${r.payback.toFixed(1)} mo` : "never"} tone={!isFinite(r.payback) || r.payback > 12 ? "bad" : undefined} />
      </div>

      <div className="grid xl:grid-cols-12 gap-4">
        <div className="xl:col-span-4 space-y-4">
          <Card title="Currency" subtitle="Money inputs/outputs display in this currency; token prices stay USD">
            <div className="flex flex-wrap items-center gap-3">
              <Select label="Display" value={cur} onChange={(v) => setCur(v as Cur)} options={[{ value: "USD", label: "USD" }, { value: "PLN", label: "PLN" }]} />
              <label className="inline-flex items-center gap-1.5 text-[12.5px] text-dim">USD→PLN rate (assumption)
                <Input type="number" step={0.01} min={0.01} value={fx} onChange={(e) => { const n = Number(e.target.value); if (n > 0) setFx(n); }} className="num w-20" />
              </label>
            </div>
          </Card>
          <Card title="Revenue & growth assumptions">
            <div className="space-y-1.5">
              <NumIn c={ctx} id="price" label="Price" unit="/month" step={0.5} isMoney />
              <NumIn c={ctx} id="users" label="Paying users" step={100} />
              <NumIn c={ctx} id="payFee" label="Payment fees" unit="% of price" step={0.1} />
              <NumIn c={ctx} id="churn" label="Churn" unit="%/month" step={0.5} />
              <NumIn c={ctx} id="cac" label="CAC" unit="/user" step={1} isMoney />
            </div>
          </Card>
          <Card title="Usage assumptions">
            <div className="space-y-1.5">
              <NumIn c={ctx} id="tasks" label="Tasks per user" unit="/month" />
              <NumIn c={ctx} id="success" label="Task success rate" unit="%" isPct01 max={100} />
              <label className="flex items-center gap-2 text-[12px] text-dim"><input type="checkbox" checked={inp.retryFailed} onChange={(e) => set("retryFailed", e.target.checked)} />
                Failed tasks are retried (attempts = tasks ÷ success)</label>
              <NumIn c={ctx} id="tokIn" label="Input tokens / task" step={500} />
              <NumIn c={ctx} id="tokOut" label="Output tokens / task" step={100} />
              <NumIn c={ctx} id="cacheHit" label="Cache hit rate (input)" unit="%" isPct01 max={100} />
              <NumIn c={ctx} id="cacheFactor" label="Cached input price" unit="% of input" isPct01 max={100} />
            </div>
          </Card>
          <Card title="Model mix & token prices" subtitle="USD per million tokens (input / output)">
            <Table head={["Tier", "Mix %", "$ in /M", "$ out /M", "Cost/task"]}>
              {([["Fast", "mixFast", "fastIn", "fastOut", r.costFast], ["Default", "mixDefault", "defIn", "defOut", r.costDef], ["Deep", "mixDeep", "deepIn", "deepOut", r.costDeep]] as const).map(([name, mk, ik, ok, c]) => (
                <tr key={name}>
                  <td>{name}</td>
                  {[mk, ik, ok].map((key) => (
                    <td key={key}><Input aria-label={`${name} ${key}`} type="number" min={0} step={key === mk ? 5 : 0.1} value={inp[key]} className="num w-16 text-right"
                      onChange={(e) => { const n = Number(e.target.value); if (Number.isFinite(n)) set(key, n); }} /></td>
                  ))}
                  <td className="num text-dim">{money(c, 4)}</td>
                </tr>
              ))}
            </Table>
            {inp.mixFast + inp.mixDefault + inp.mixDeep !== 100 && <div className="text-[11px] text-amber-500 mt-1">Mix sums to {inp.mixFast + inp.mixDefault + inp.mixDeep}% — shares are normalised.</div>}
          </Card>
          <Card title="Other cost assumptions">
            <div className="space-y-1.5">
              <NumIn c={ctx} id="infra" label="Infra per user" unit="/month" step={0.1} isMoney />
              <NumIn c={ctx} id="telMin" label="Telephony minutes / user" unit="/month" />
              <NumIn c={ctx} id="telCost" label="Telephony cost" unit="/min" step={0.005} isMoney />
            </div>
          </Card>
        </div>

        <div className="xl:col-span-8 space-y-4">
          <Card title="Monthly cost stack per user" subtitle={`Revenue ${money(inp.price)} · COGS ${money(r.cogs)} · break-even price ${money(r.breakEvenPrice)}`}>
            <Chart height={130} ariaLabel="Stacked bar of per-user monthly costs and contribution" option={{
              tooltip: { trigger: "item", formatter: (p: any) => `${p.seriesName}: ${money(p.value)}` },
              legend: { top: 0 }, grid: { left: 8, right: 16, top: 30, bottom: 8, containLabel: true },
              xAxis: { type: "value", axisLabel: { formatter: (v: number) => (v * k).toFixed(1) } }, yAxis: { type: "category", data: ["per user"] },
              series: [
                { name: "LLM", type: "bar", stack: "s", data: [r.llm], itemStyle: { color: "#a78bfa" } },
                { name: "Infra", type: "bar", stack: "s", data: [inp.infra], itemStyle: { color: "#60a5fa" } },
                { name: "Telephony", type: "bar", stack: "s", data: [r.tel], itemStyle: { color: "#fbbf24" } },
                { name: "Payment fees", type: "bar", stack: "s", data: [r.fees], itemStyle: { color: "#94a3b8" } },
                { name: "Contribution", type: "bar", stack: "s", data: [Math.max(0, r.contribution)], itemStyle: { color: "#34d399" } },
              ],
            }} />
            <Table head={["Line", "Per user / month", "Share of price", `All users (${inp.users.toLocaleString()})`]}>
              {[["Revenue", inp.price], [`LLM (${r.attempts.toFixed(1)} attempts → ${r.successful.toFixed(1)} successes)`, r.llm], ["Infra", inp.infra], ["Telephony", r.tel], ["Payment fees", r.fees], ["Contribution", r.contribution]].map(([n, v]) => (
                <tr key={n as string}><td>{n}</td><td className="num">{money(v as number)}</td><td className="num">{inp.price ? (((v as number) / inp.price) * 100).toFixed(1) + "%" : "—"}</td><td className="num">{money((v as number) * inp.users, 0)}</td></tr>
              ))}
            </Table>
          </Card>
          <Card title="Sensitivity" subtitle="All other assumptions held constant"
            actions={<Select label="Vary" value={sens} onChange={(v) => setSens(v as any)} options={[{ value: "price", label: "Price" }, { value: "success", label: "Success rate" }]} />}>
            <Chart height={320} ariaLabel={`Gross margin and cost per successful task versus ${sens}`} option={{
              tooltip: { trigger: "axis", valueFormatter: undefined },
              legend: { top: 0, data: ["Gross margin", "Cost / successful task", "LTV/CAC"] },
              grid: { left: 8, right: 8, top: 32, bottom: 24, containLabel: true },
              xAxis: { type: "category", name: sens === "price" ? `price (${cur})` : "success rate", nameLocation: "middle", nameGap: 26,
                data: sensData.map((d) => (sens === "price" ? (d.x * k).toFixed(1) : `${Math.round(d.x * 100)}%`)) },
              yAxis: [{ type: "value", name: "margin", axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` }, min: (v: any) => Math.min(-0.5, v.min) },
                { type: "value", name: cur, splitLine: { show: false } }],
              series: [
                { name: "Gross margin", type: "line", smooth: true, showSymbol: false, data: sensData.map((d) => +d.margin.toFixed(4)),
                  markLine: { silent: true, symbol: "none", lineStyle: { type: "dashed" }, data: [{ yAxis: 0 }], label: { formatter: "break-even" } } },
                { name: "Cost / successful task", type: "line", yAxisIndex: 1, smooth: true, showSymbol: false, data: sensData.map((d) => +(d.cps * k).toFixed(4)) },
                { name: "LTV/CAC", type: "line", yAxisIndex: 1, showSymbol: false, lineStyle: { type: "dotted" }, data: sensData.map((d) => (isFinite(d.ltvCac) ? +d.ltvCac.toFixed(2) : null)) },
              ],
            }} />
            <div className="text-[11px] text-faint">Left axis: gross margin. Right axis: cost per successful task ({cur}) and LTV/CAC (×). Current value: {sens === "price" ? money(inp.price) : `${(inp.success * 100).toFixed(0)}%`}.</div>
          </Card>
        </div>
      </div>
    </div>
  );
}

type Ctx = { inp: EconInputs; set: (key: keyof EconInputs, v: number | boolean) => void; k: number; cur: Cur };

function NumIn({ c, id, label, unit, step = 1, min = 0, max, isMoney, isPct01 }: { c: Ctx; id: NumKey; label: string; unit?: string; step?: number; min?: number; max?: number; isMoney?: boolean; isPct01?: boolean }) {
  const { inp, set, k, cur } = c;
    const raw = inp[id] as number;
    const shown = isMoney ? +(raw * k).toFixed(4) : isPct01 ? +(raw * 100).toFixed(2) : raw;
    return (
      <label className="grid grid-cols-[minmax(0,1fr)_7rem] items-center gap-2 text-[12px]">
        <span className="text-dim">{label}{unit && <span className="text-faint"> ({isMoney ? (cur === "PLN" ? "PLN" : "USD") + unit : unit})</span>}</span>
        <Input type="number" step={step} min={min} max={max} value={Number.isFinite(shown) ? shown : 0} className="num text-right w-full"
          onChange={(e) => { const n = Number(e.target.value); if (!Number.isFinite(n)) return; set(id, isMoney ? n / k : isPct01 ? n / 100 : n); }} />
      </label>
    );
  }
