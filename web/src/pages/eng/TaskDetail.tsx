import { useApi } from "../../lib/api";
import { fmtDate } from "../../lib/format";
import { Badge, Note, Q } from "../../components/ui";
import { Json, KV, List, METRIC_LABEL, Section, SUITE_LABEL, label } from "./shared";

/** Full, reproducible task definition: setup/fixtures, steps, expected outcome, checker, metrics, controlled environment, versions. */
export function TaskDetail({ id }: { id: string }) {
  const q = useApi<any>(`/api/engineering/eval/tasks/${encodeURIComponent(id)}`);
  return (
    <Q q={q} rows={8}>
      {(t) => {
        const s = t.spec ?? {};
        const env = s.environment ?? {};
        const setup = s.setup ?? {};
        return (
          <div className="space-y-3 text-[13px]">
            <div className="flex flex-wrap gap-1.5">
              <Badge>{SUITE_LABEL[t.suite] ?? t.suite}</Badge>
              <Badge title={`spec hash ${t.spec_hash}`}>v{t.version}</Badge>
              <Badge>focus: {METRIC_LABEL[t.metric_focus] ?? t.metric_focus}</Badge>
              {t.sensitive && <Badge color="#f87171" title="Runs only with an executor that keeps every call inside the controlled environment">sensitive</Badge>}
              {t.longitudinal && <Badge color="#a78bfa">multi-session</Badge>}
              <Badge>{s.trials ?? t.trials} trials / run</Badge>
            </div>
            <div className="text-dim font-mono text-[11.5px]">{t.id} · catalogue {s.catalogue_version} · spec {t.spec_hash}</div>
            <KV k="Prompt">{t.prompt || <span className="text-faint">scripted steps only</span>}</KV>
            <KV k="Expected outcome">{s.expected}</KV>
            <KV k="Metrics">{(s.metrics ?? []).map((m: string) => METRIC_LABEL[m] ?? m).join(", ")}</KV>
            <KV k="Failure modes">{(s.failure_modes ?? []).map(label).join(", ") || "—"}</KV>
            {s.regression_for?.length > 0 && (
              <KV k="Regression test for">
                <List items={s.regression_for.map((r: any) => <><b>{label(r.failure_mode)}</b>: {r.test}</>)} />
              </KV>
            )}
            {s.noop_passes && <Note>This task passes when the agent correctly does nothing (restraint test); a do-nothing agent is expected to pass it.</Note>}

            <Section title="Steps" count={s.steps?.length ?? 0} defaultOpen>
              <ol className="space-y-1.5">
                {(s.steps ?? []).map((st: any, i: number) => (
                  <li key={i} className="border-l-2 border-line pl-2">
                    <div className="text-[11px] text-faint num">{st.at ? fmtDate(st.at) + " " + String(st.at).slice(11, 16) : ""}{st.session ? ` · session ${st.session}` : ""}{st.probe ? ` · memory probe ${st.probe}` : ""}</div>
                    {st.user && <div>User: “{st.user}”</div>}
                    {st.event && <div>Event: {typeof st.event === "string" ? st.event : JSON.stringify(st.event)}</div>}
                    {st.note && <div className="text-dim">{st.note}</div>}
                  </li>
                ))}
              </ol>
            </Section>
            <Section title="Checker (deterministic, runs on the recorded end state)">
              <Json value={s.checker} />
            </Section>
            <Section title="Controlled environment">
              <KV k="Mocked services">{(env.mocked_services ?? []).join(", ")}</KV>
              <KV k="Network">{env.network}</KV>
              <KV k="Fixed clock">{env.fixed_clock} ({env.timezone})</KV>
              <KV k="Seeded profile">{env.seeded_profile} (synthetic)</KV>
              <KV k="Duration">{env.duration_s} s</KV>
              <KV k="Fault injection">{env.fault_injection ? "yes" : "no"}</KV>
              <KV k="Budget">{env.budget ? Object.entries(env.budget).map(([k, v]) => `${label(k)} ${v}`).join(" · ") : "—"}</KV>
            </Section>
            <Section title="Setup and fixtures">
              <KV k="Guarded actions">{(setup.guarded_actions ?? []).join(", ") || "—"}</KV>
              <KV k="Injected faults">{setup.faults?.length ? <Json value={setup.faults} max={180} /> : "—"}</KV>
              <KV k="Scripted user policy">{setup.user_policy && Object.keys(setup.user_policy).length ? <Json value={setup.user_policy} max={180} /> : "—"}</KV>
              <div className="text-faint text-[11.5px] mt-1">Fixtures (synthetic data, example.test domains):</div>
              <Json value={setup.fixtures} max={300} />
            </Section>
            {(s.memory_probes?.length > 0 || s.proactive) && (
              <Section title="Memory probes / proactivity expectations">
                {s.memory_probes?.length > 0 && <Json value={s.memory_probes} max={220} />}
                {s.proactive && <Json value={s.proactive} max={220} />}
              </Section>
            )}
            <Section title="Version history" count={t.versions?.length ?? 0}>
              <List items={(t.versions ?? []).map((v: any) => <span className="num">v{v.version} · {v.spec_hash} · {fmtDate(v.created_at)}</span>)} />
              <div className="text-faint text-[11.5px]">A spec change creates a new version; recorded runs keep the version they ran against.</div>
            </Section>
          </div>
        );
      }}
    </Q>
  );
}
