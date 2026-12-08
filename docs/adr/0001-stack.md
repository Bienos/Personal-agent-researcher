# ADR 0001: Python/FastAPI backend, React/Vite SPA
Status: accepted

**Context.** The system needs scraping, data processing and numerical work (LSA, scoring), plus a rich interactive dashboard. It must be operable by one developer and deployable on Render.

**Decision.**
- Backend: Python 3.13, FastAPI, httpx, numpy and scikit-learn.
- Frontend: React 18, TypeScript, Vite, Tailwind v4, TanStack Query and ECharts.
- One process serves the API and the built SPA. The worker is a separate process that uses the same package.

**Consequences.** There are two toolchains, but each is boring and well supported. There is no SSR, which is fine for an internal tool.
