import clsx from "clsx";
import { Calculator, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { SavedViews } from "../components/Actions";
import { Button, Card, Input, Note, PageHeader, Select } from "../components/ui";
import { Fig, Hero, MiniLine, Segmented } from "../components/viz";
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
  const money = (v: number, d = 2) => {
    if (!isFinite(v)) return "∞";
    const n = Math.abs(v * k).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    return `${v < 0 ? "-" : ""}${cur === "PLN" ? `${n} zł` : `$${n}`}`;
  };
  const set = (key: keyof EconInputs, v: number | boolean) => setInp({ ...inp, [key]: v });

  const ctx: Ctx = { inp, set, k, cur };

  const sensData = useMemo(() => {
    const xs = sens === "price" ? Array.from({ length: 31 }, (_, i) => +(inp.price * (0.25 + i * 0.075)).toFixed(2)) : Array.from({ length: 19 }, (_, i) => +(0.1 + i * 0.05).toFixed(2));
    return xs.map((x) => { const c = compute(sens === "price" ? { ...inp, price: x } : { ...inp, success: x }); return { x, margin: c.margin, cps: c.costPerSuccess, ltvCac: c.ltvCac }; });
  }, [inp, sens]);
  const pct = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
  const negInk = (v: number, node: React.ReactNode) => (v < 0 ? <span style={{ color: "var(--viz-neg)" }}>{node}</span> : node);

  return (
    <div>
      <PageHeader icon={<Calculator size={18} />} title="Unit Economics"
        subtitle="Scenario simulator for a consumer personal agent. Every input is an editable assumption — nothing on this page is verified market data."
        actions={<>
          <SavedViews<State> workspace="economics" state={{ inputs: inp, currency: cur, fx }} onLoad={(s) => { if (s.inputs) setInp({ ...DEFAULTS, ...s.inputs }); if (s.currency) setCur(s.currency); if (s.fx) setFx(s.fx); }} />
          <Button size="sm" variant="ghost" onClick={() => setInp(DEFAULTS)}><RotateCcw size={12} />Defaults</Button>
        </>} />
      <Note><b>Assumptions, not data.</b> Defaults are illustrative starting points (token prices are indicative list-price tiers, not quotes). Everything below follows from the inputs, so figures and bars are not marked as assumed one by one. Save scenarios to compare; validate with real usage telemetry and Evaluation Lab cost measurements.</Note>

      <div className="space-y-6 my-5" data-testid="econ-kpis">
        <Hero value={negInk(r.contribution, money(r.contribution))}>
          contribution per user, per month
          <div className="text-[12px] text-faint">from your assumptions · gross margin {negInk(r.margin, pct(r.margin))} at a price of {money(inp.price)}</div>
        </Hero>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-x-8 gap-y-5">
          <Fig n={money(r.costPerTask, 4)} label="cost per task" hint="blended model mix, per attempt" />
          <Fig n={money(r.costPerSuccess, 4)} label="cost per successful task" hint={`÷ ${(inp.success * 100).toFixed(0)}% success`} />
          <Fig n={negInk(r.ltv, money(r.ltv, 0))} label="lifetime value" hint={`${r.lifetimeMonths.toFixed(1)} months average lifetime`} />
          <Fig n={isFinite(r.ltvCac) ? negInk(r.ltvCac - 1, `${r.ltvCac.toFixed(2)}×`) : "∞"} label="LTV / CAC"
            hint={!isFinite(r.ltvCac) ? "no acquisition cost entered" : r.ltvCac < 1 ? "below 1×: lifetime does not repay acquisition" : r.ltvCac < 3 ? "under 3×, a common rule of thumb" : "at or above 3×, a common rule of thumb"} />
          <Fig n={isFinite(r.payback) ? negInk(12 - r.payback, `${r.payback.toFixed(1)} mo`) : negInk(-1, "never")} label="CAC payback"
            hint={!isFinite(r.payback) ? "contribution is not positive" : r.payback > 12 ? "longer than a year" : "within a year"} />
        </div>
      </div>

      <div className="grid xl:grid-cols-12 gap-4">
        <div className="xl:col-span-4 space-y-4">
          <Card title="Currency" subtitle="Money inputs and outputs display in this currency; token prices stay USD">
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
            <Table head={["Tier", "Mix %", "$ in /M", "$ out /M", "Per task"]}>
              {([["Fast", "mixFast", "fastIn", "fastOut", r.costFast], ["Default", "mixDefault", "defIn", "defOut", r.costDef], ["Deep", "mixDeep", "deepIn", "deepOut", r.costDeep]] as const).map(([name, mk, ik, ok, c]) => (
                <tr key={name}>
                  <td>{name}</td>
                  {[mk, ik, ok].map((key) => (
                    <td key={key}><Input aria-label={`${name} ${key}`} type="number" min={0} step={key === mk ? 5 : 0.1} value={inp[key]} className="num w-14 text-right"
                      onChange={(e) => { const n = Number(e.target.value); if (Number.isFinite(n)) set(key, n); }} /></td>
                  ))}
                  <td className="num text-dim">{money(c, 4)}</td>
                </tr>
              ))}
            </Table>
            {inp.mixFast + inp.mixDefault + inp.mixDeep !== 100 && <div className="text-[11px] text-dim mt-1">Mix sums to {inp.mixFast + inp.mixDefault + inp.mixDeep}% — shares are normalised.</div>}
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
          <Card title="Where the price goes" subtitle={`Per user, per month. Revenue ${money(inp.price)} · COGS ${money(r.cogs)} · break-even price ${money(r.breakEvenPrice)}`}>
            <CostRows inp={inp} r={r} money={money} />
          </Card>
          <Card title="Sensitivity" subtitle="One input varies, every other assumption stays as entered. Each measure has its own scale, so none is plotted against another."
            actions={<Segmented label="Vary" value={sens} onChange={setSens} options={[{ id: "price", label: "Price" }, { id: "success", label: "Success rate" }]} />}>
            {sens === "price" && !(inp.price > 0) ? <div className="text-[12.5px] text-dim">Enter a price above zero to see how the result changes with it.</div> : (
              <div className="space-y-6" data-testid="econ-sens">
                <MiniLine title="Gross margin" nowText={`now ${pct(r.margin)}`} xs={sensData.map((d) => d.x)} ys={sensData.map((d) => d.margin)}
                  now={{ x: sens === "price" ? inp.price : inp.success, y: r.margin }} refs={[{ y: 0, label: "break-even" }]}
                  xName={sens === "price" ? "price" : "success"} xFmt={(x) => (sens === "price" ? money(x) : pct(x, 0))} yFmt={(y) => pct(y, 0)}
                  ariaLabel={`Gross margin as ${sens === "price" ? "price" : "task success rate"} varies, with the current value marked`} />
                {sens === "success"
                  ? <MiniLine title="Cost per successful task" nowText={`now ${money(r.costPerSuccess, 4)}`} xs={sensData.map((d) => d.x)} ys={sensData.map((d) => d.cps)}
                      now={{ x: inp.success, y: r.costPerSuccess }} xName="success" xFmt={(x) => pct(x, 0)} yFmt={(y) => money(y, 4)} delay=".1s"
                      ariaLabel="Cost per successful task as the success rate varies, with the current value marked" />
                  : <div className="text-[12px] text-faint">Cost per task does not depend on price, so it is not drawn here. Switch to success rate to see it.</div>}
                <MiniLine title="LTV / CAC" nowText={isFinite(r.ltvCac) ? `now ${r.ltvCac.toFixed(2)}×` : "now ∞"} xs={sensData.map((d) => d.x)} ys={sensData.map((d) => (isFinite(d.ltvCac) ? d.ltvCac : null))}
                  now={{ x: sens === "price" ? inp.price : inp.success, y: isFinite(r.ltvCac) ? r.ltvCac : null }} refs={[{ y: 3, label: "3× rule of thumb" }]} delay=".2s"
                  xName={sens === "price" ? "price" : "success"} xFmt={(x) => (sens === "price" ? money(x) : pct(x, 0))} yFmt={(y) => `${y.toFixed(1)}×`}
                  ariaLabel={`LTV to CAC ratio as ${sens === "price" ? "price" : "task success rate"} varies, with the current value marked`} />
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

/** Revenue, each cost and what is left, all on one scale so the bars can be compared by length. */
function CostRows({ inp, r, money }: { inp: EconInputs; r: ReturnType<typeof compute>; money: (v: number, d?: number) => string }) {
  const rows: { key: string; label: string; hint?: string; v: number; color: string; strong?: boolean }[] = [
    { key: "rev", label: "Revenue", v: inp.price, color: "var(--viz-soft)" },
    { key: "llm", label: "LLM", hint: `${r.attempts.toFixed(1)} attempts → ${r.successful.toFixed(1)} successes`, v: r.llm, color: "var(--viz-gray)" },
    { key: "infra", label: "Infra", v: inp.infra, color: "var(--viz-gray)" },
    { key: "tel", label: "Telephony", v: r.tel, color: "var(--viz-gray)" },
    { key: "fees", label: "Payment fees", v: r.fees, color: "var(--viz-gray)" },
    { key: "contrib", label: r.contribution < 0 ? "Loss" : "Contribution", v: r.contribution, color: r.contribution < 0 ? "var(--viz-neg)" : "var(--viz)", strong: true },
  ];
  const max = Math.max(1e-9, inp.price, r.cogs, Math.abs(r.contribution));
  const grid = "sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_5.5rem_3.5rem_6.5rem]";
  return (
    <div data-testid="econ-cost">
      <div className={clsx("hidden sm:grid gap-3 text-[11px] text-faint px-1.5 pb-1 border-b border-line", grid)}>
        <span>Line</span><span /><span className="text-right">Per user</span><span className="text-right">Of price</span><span className="text-right">{`All ${inp.users.toLocaleString()} users`}</span>
      </div>
      <ul>
        {rows.map((row, i) => (
          <li key={row.key} className={clsx("grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1 items-center px-1.5 py-2 text-[13px]", grid, row.strong && "border-t border-dashed border-line mt-1")}>
            <span className="min-w-0"><span className={row.strong ? "font-semibold" : undefined}>{row.label}</span>{row.hint && <span className="block text-[11px] text-faint">{row.hint}</span>}</span>
            <span className="num text-right font-semibold sm:order-3">{money(row.v)}</span>
            <span className="col-span-2 sm:col-span-1 sm:order-2 block h-3 border-l border-line">
              <span className="block h-3 viz-growx" title={money(row.v)} style={{ width: `${Math.min(100, (100 * Math.abs(row.v)) / max)}%`, background: row.color, borderRadius: "0 4px 4px 0", ["--d" as string]: `${0.1 + i * 0.05}s` }} />
            </span>
            <span className="hidden sm:block num text-right text-dim sm:order-4">{inp.price ? `${((row.v / inp.price) * 100).toFixed(1)}%` : "—"}</span>
            <span className="hidden sm:block num text-right text-dim sm:order-5">{money(row.v * inp.users, 0)}</span>
          </li>
        ))}
      </ul>
      <div className="mt-2 text-[11.5px] text-faint">Costs are gray, revenue light blue and what is left blue; a loss turns red. Bars share one scale.</div>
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
