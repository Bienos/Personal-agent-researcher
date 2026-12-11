import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";
import { EvidenceProvider } from "./components/Evidence";
import { Layout } from "./components/Layout";
import { Empty, Loading } from "./components/ui";

const pages = {
  CommandCentre: lazy(() => import("./pages/CommandCentre")),
  Market: lazy(() => import("./pages/MarketObservatory")),
  Trends: lazy(() => import("./pages/Trends")),
  Competitors: lazy(() => import("./pages/CompetitorExplorer")),
  Product: lazy(() => import("./pages/ProductDetail")),
  Capabilities: lazy(() => import("./pages/CapabilityMatrix")),
  Evolution: lazy(() => import("./pages/ProductEvolution")),
  Consumers: lazy(() => import("./pages/ConsumerIntelligence")),
  Architecture: lazy(() => import("./pages/ArchitectureIntelligence")),
  MemoryLab: lazy(() => import("./pages/MemoryLab")),
  Failures: lazy(() => import("./pages/FailureAtlas")),
  Library: lazy(() => import("./pages/ResearchLibrary")),
  OpenSource: lazy(() => import("./pages/OpenSourceRadar")),
  Benchmarks: lazy(() => import("./pages/BenchmarkLab")),
  Graph: lazy(() => import("./pages/KnowledgeGraph")),
  Opportunities: lazy(() => import("./pages/OpportunityRadar")),
  Doddy: lazy(() => import("./pages/DoddyEngineering")),
  Strategy: lazy(() => import("./pages/StrategyStudio")),
  Economics: lazy(() => import("./pages/UnitEconomics")),
  ResearchOps: lazy(() => import("./pages/ResearchOps")),
  Bookmarks: lazy(() => import("./pages/Bookmarks")),
  EvalLab: lazy(() => import("./pages/EvaluationLab")),
  EngProposals: lazy(() => import("./pages/EngineeringProposals")),
  AgentBuilders: lazy(() => import("./pages/AgentBuilders")),
};

export default function App() {
  return (
    <EvidenceProvider>
      <Layout>
        <Suspense fallback={<Loading rows={6} />}>
          <Routes>
            <Route path="/" element={<pages.CommandCentre />} />
            <Route path="/market" element={<pages.Market />} />
            <Route path="/trends" element={<pages.Trends />} />
            <Route path="/competitors" element={<pages.Competitors />} />
            <Route path="/competitors/:slug" element={<pages.Product />} />
            <Route path="/agent-builders" element={<pages.AgentBuilders />} />
            <Route path="/capabilities" element={<pages.Capabilities />} />
            <Route path="/evolution" element={<pages.Evolution />} />
            <Route path="/consumers" element={<pages.Consumers />} />
            <Route path="/architecture" element={<pages.Architecture />} />
            <Route path="/memory-lab" element={<pages.MemoryLab />} />
            <Route path="/failures" element={<pages.Failures />} />
            <Route path="/library" element={<pages.Library />} />
            <Route path="/open-source" element={<pages.OpenSource />} />
            <Route path="/benchmarks" element={<pages.Benchmarks />} />
            <Route path="/graph" element={<pages.Graph />} />
            <Route path="/opportunities" element={<pages.Opportunities />} />
            <Route path="/doddy" element={<pages.Doddy />} />
            <Route path="/strategy" element={<pages.Strategy />} />
            <Route path="/economics" element={<pages.Economics />} />
            <Route path="/research-ops" element={<pages.ResearchOps />} />
            <Route path="/bookmarks" element={<pages.Bookmarks />} />
            <Route path="/eval-lab" element={<pages.EvalLab />} />
            <Route path="/engineering" element={<pages.EngProposals />} />
            <Route path="*" element={<Empty title="Page not found">Use the sidebar or ⌘K to navigate.</Empty>} />
          </Routes>
        </Suspense>
      </Layout>
    </EvidenceProvider>
  );
}
