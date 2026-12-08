import { ArrowRight, HelpCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { Card, CategoryPill, Q, SourceLink } from "../../components/ui";
import { useApi } from "../../lib/api";

/** The six founder questions, each answered from stored data with links to the evidence. */
export function FounderQuestions() {
  const q = useApi<any>("/api/founder", { refetchInterval: 60_000 } as any);
  return (
    <Q q={q} rows={4}>
      {(d) => (
        <section aria-label="Founder questions" className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
          {d.questions.map((x: any) => (
            <Card key={x.id} title={<span className="flex items-center gap-1.5"><HelpCircle size={13} className="text-accent" />{x.question}</span>}
              actions={<Link to={x.route} className="text-[12px] whitespace-nowrap" aria-label={`Open evidence for: ${x.question}`}>Evidence <ArrowRight size={11} className="inline" /></Link>}>
              <div className="font-medium text-[13px] leading-snug mb-2">{x.headline}</div>
              <ul className="space-y-1">
                {x.items.slice(0, 4).map((i: any, k: number) => (
                  <li key={k} className="text-[12px] text-dim flex flex-wrap items-baseline gap-1">
                    {i.category && <CategoryPill category={i.category} />}
                    {i.route ? <Link to={i.route} className="hover:underline">{i.text}</Link> : <span>{i.text}</span>}
                    {i.url && <SourceLink url={i.url} />}
                  </li>
                ))}
              </ul>
              <div className="text-[11px] text-faint mt-2">{x.basis}</div>
            </Card>
          ))}
        </section>
      )}
    </Q>
  );
}
