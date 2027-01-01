import { loadView } from "../components/loadView";
import type { ViewProps } from "../components/AnalysisView";
import { researchTitles } from "../components/researchTitles";
import ViewNav from "../components/ViewNav";

const SingleResearch = loadView(() => import("./SingleResearch"));
const ReviewPage = loadView<ViewProps>(() => import("./OpportunityReviews").then(m => ({ default: m.ReviewPage })));
const KnowledgePage = loadView<ViewProps>(() => import("./OpportunityReviews").then(m => ({ default: m.KnowledgePage })));
const DecisionCards = loadView(() => import("./DecisionCards"));
const ResearchCatalog = loadView(() => import("./ResearchCatalog"));
const Briefings = loadView(() => import("./Briefings"));
const Opportunities = loadView(() => import("./Opportunities"));
const Brinson = loadView(() => import("./Brinson"));
const Factors = loadView(() => import("./Factors"));
const MonteCarlo = loadView(() => import("./MonteCarlo"));
const Analog = loadView(() => import("./Analog"));
const ForwardReturns = loadView(() => import("./ForwardReturns"));
const SignalHistory = loadView(() => import("./SignalHistory"));
const PortfolioResearch = loadView(() => import("./PortfolioResearch"));
const Execution = loadView(() => import("./Execution"));
const Coverage = loadView(() => import("./Coverage"));
const Studies = loadView(() => import("./Studies"));
const Validation = loadView(() => import("./Validation"));
const Company = loadView(() => import("./Company"));
const Evidence = loadView(() => import("./Evidence"));

export default function ResearchPage(props: { targetDate: string; refreshKey: number; onRetry: () => void }) {
  const path = window.location.pathname.replace(/\/$/, "");
  const history = path === "/research/signals";
  const views = [
    ["/research/catalog",ResearchCatalog],
    ["/research/briefings",Briefings],
    ["/research/evidence",Evidence],
    ["/research/coverage",Coverage],
    ["/research/company",Company],
    ["/research/studies",Studies],
    ["/research/r18",Validation],
    ["/research/opportunities",Opportunities],
    ["/research/execution",Execution],
    ["/research/reviews",ReviewPage],
    ["/research/knowledge",KnowledgePage],
    ["/research",SingleResearch],
    ["/research/portfolio",PortfolioResearch],
    ["/research/signals",SignalHistory],
    ["/research/forward",ForwardReturns],
    ["/research/analog",Analog],
    ["/research/cards",DecisionCards],
    ["/research/brinson",Brinson],
    ["/research/factors",Factors],
    ["/research/monte-carlo",MonteCarlo],
  ] as const;
  const [active,View] = views.find(([href])=>href===path) ?? views.find(([href])=>href==="/research")!;
  return <main className="main-content research-content">
    <ViewNav title="研究" tabs={researchTitles} active={active} date={props.targetDate}
      note={history ? "截至当前" : undefined}/>
    <View {...props}/>
  </main>;
}
