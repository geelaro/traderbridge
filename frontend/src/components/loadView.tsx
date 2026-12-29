import { useEffect, useState, type ComponentType } from "react";
import { LoadingBlock } from "./Shared";

// Route data effects should start as soon as the module is ready, without
// waiting for a Suspense fallback's minimum display time. PageBoundary handles errors.
export function loadView<P extends object>(load: () => Promise<{default: ComponentType<P>}>) {
  return function AsyncView(props: P) {
    const [result, setResult] = useState<{View: ComponentType<P>} | {error: unknown}>();
    useEffect(() => {
      let active = true;
      load().then(
        module => { if (active) setResult({View: module.default}); },
        error => { if (active) setResult({error}); },
      );
      return () => { active = false; };
    }, []);
    if (!result) return <LoadingBlock rows={5}/>;
    if ("error" in result) throw result.error;
    return <result.View {...props}/>;
  };
}
