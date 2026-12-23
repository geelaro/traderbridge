import { Component, Suspense, type ReactNode } from "react";
import { ErrorBlock, LoadingBlock } from "./Shared";

// A cached HTML entry may reference an old chunk after deployment.
// Retry only on request, with fresh HTML and a new module cache.
export default class PageBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return <main className="main-content">
        <ErrorBlock message="页面加载失败，请重新加载页面。" onRetry={() => window.location.reload()} />
      </main>;
    }
    return <Suspense fallback={<main className="main-content"><LoadingBlock rows={5} /></main>}>
      {this.props.children}
    </Suspense>;
  }
}
